package com.example.events.service;

import com.example.events.config.ApiProperties;
import com.example.events.model.Append;
import com.example.events.model.EventResult;
import com.example.events.model.PayloadRow;
import com.example.events.repository.EventRepository;
import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.github.benmanes.caffeine.cache.Cache;
import com.github.benmanes.caffeine.cache.Caffeine;
import java.time.Duration;
import java.util.Arrays;
import java.util.List;
import java.util.Optional;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;
import org.springframework.stereotype.Service;

/** Accepting appends and serving accumulated event results. */
@Service
public class EventService {
    /** Cached result for one event: every stored row with seq <= maxSeq, merged, plus its JSON. */
    private record CachedResult(long maxSeq, int[] payload, byte[] json) {}

    private final IngestBatcher batcher;
    private final EventRepository repository;
    private final ObjectMapper mapper;
    private final Duration ackTimeout;
    private final Cache<String, CachedResult> results;

    public EventService(IngestBatcher batcher, EventRepository repository, ObjectMapper mapper, ApiProperties props) {
        this.batcher = batcher;
        this.repository = repository;
        this.mapper = mapper;
        this.ackTimeout = props.ingest().ackTimeout();
        this.results = Caffeine.newBuilder()
                .maximumWeight(props.lookup().cacheMaxBytes())
                .<String, CachedResult>weigher((id, r) -> (int) Math.min(Integer.MAX_VALUE,
                        64L + id.length() * 2L + r.payload().length * 4L + r.json().length))
                .build();
    }

    /**
     * Validates the body and returns once the append is durably stored. Retries of a stored
     * (eventId, appendId) succeed without changing anything.
     *
     * @param warmup startup warm-up traffic, stored in the warm-up table
     * @throws com.example.events.model.InvalidInputException for a body outside the contract
     * @throws IngestUnavailableException if the append could not be committed in time
     */
    public void accept(byte[] body, boolean warmup) throws InterruptedException {
        Append append = AppendValidator.parseAppend(body);
        try {
            batcher.submit(append, warmup).get(ackTimeout.toMillis(), TimeUnit.MILLISECONDS);
        } catch (ExecutionException e) {
            if (e.getCause() instanceof IngestUnavailableException unavailable) throw unavailable;
            throw new IngestUnavailableException("database write failed", e.getCause());
        } catch (TimeoutException e) {
            throw new IngestUnavailableException("commit timed out", e);
        }
    }

    /**
     * JSON lookup result with every stored append's readings, sorted; empty if the event is unknown.
     * Only rows newer than the cached result are read from the database.
     *
     * @param warmup startup warm-up traffic, read from the warm-up table. Warm-up event IDs carry a random
     *     per-boot prefix, and the cache is cleared when warm-up ends, so the two never share an entry.
     */
    public Optional<byte[]> lookup(String eventId, boolean warmup) {
        AppendValidator.validateEventId(eventId);
        CachedResult cached = results.getIfPresent(eventId);
        List<PayloadRow> rows = repository.findPayloadsSince(eventId, cached == null ? 0 : cached.maxSeq(), warmup);
        if (rows.isEmpty()) {
            return cached == null ? Optional.empty() : Optional.of(cached.json());
        }
        int[] merged = merge(cached == null ? new int[0] : cached.payload(), rows);
        byte[] json;
        try {
            json = mapper.writeValueAsBytes(new EventResult(eventId, merged));
        } catch (JsonProcessingException e) {
            throw new IllegalStateException(e);
        }
        var next = new CachedResult(rows.getLast().seq(), merged, json);
        // A concurrent lookup may have cached a newer result; keep whichever covers more rows.
        results.asMap().merge(eventId, next, (old, fresh) -> old.maxSeq() >= fresh.maxSeq() ? old : fresh);
        return Optional.of(json);
    }

    /** Drops every cached result; used when warm-up ends, so no warm-up entry outlives it. */
    public void clearCache() {
        results.invalidateAll();
    }

    /** Merges sorted {@code base} with the new rows' readings. */
    static int[] merge(int[] base, List<PayloadRow> rows) {
        int added = 0;
        for (PayloadRow row : rows) added += row.payload().length;
        int[] delta = new int[added];
        int pos = 0;
        for (PayloadRow row : rows) {
            System.arraycopy(row.payload(), 0, delta, pos, row.payload().length);
            pos += row.payload().length;
        }
        Arrays.sort(delta);
        if (base.length == 0) return delta;

        int[] out = new int[base.length + delta.length];
        int i = 0, j = 0, k = 0;
        while (i < base.length && j < delta.length) {
            out[k++] = base[i] <= delta[j] ? base[i++] : delta[j++];
        }
        System.arraycopy(base, i, out, k, base.length - i);
        System.arraycopy(delta, j, out, k + base.length - i, delta.length - j);
        return out;
    }
}
