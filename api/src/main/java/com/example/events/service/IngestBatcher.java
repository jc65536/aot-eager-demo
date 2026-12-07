package com.example.events.service;

import com.example.events.config.ApiProperties;
import com.example.events.model.Append;
import com.example.events.repository.EventRepository;
import jakarta.annotation.PreDestroy;
import java.time.Duration;
import java.util.ArrayList;
import java.util.List;
import java.util.concurrent.BlockingQueue;
import java.util.concurrent.CompletableFuture;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.stereotype.Component;

/**
 * Group commit: one writer thread drains whatever appends are queued into a single INSERT transaction,
 * then completes each request's future. Batches grow with load and stay small when traffic is quiet,
 * with no artificial delay. This is the only code path that inserts rows (see {@link EventRepository}).
 */
@Component
public class IngestBatcher {
    private static final Logger log = LoggerFactory.getLogger(IngestBatcher.class);

    /** {@code warmup} is fixed when the request is admitted, so it can't change while the append waits. */
    private record Pending(Append append, boolean warmup, CompletableFuture<Void> committed) {}

    private final EventRepository repository;
    private final int maxBatch;
    private final BlockingQueue<Pending> queue;
    private final AtomicInteger inFlight = new AtomicInteger();
    private final Thread writer;
    private volatile boolean running = true;

    public IngestBatcher(EventRepository repository, ApiProperties props) {
        this.repository = repository;
        this.maxBatch = props.ingest().maxBatch();
        this.queue = new LinkedBlockingQueue<>(props.ingest().queueCapacity());
        this.writer = Thread.ofPlatform().name("ingest-writer").start(this::run);
    }

    /**
     * Completes once the append is committed (or was already stored).
     *
     * @param warmup store it in the warm-up table (startup warm-up traffic only)
     */
    public CompletableFuture<Void> submit(Append append, boolean warmup) {
        var pending = new Pending(append, warmup, new CompletableFuture<>());
        inFlight.incrementAndGet();
        if (!running || !queue.offer(pending)) {
            inFlight.decrementAndGet();
            pending.committed().completeExceptionally(new IngestUnavailableException("ingest queue full", null));
        }
        return pending.committed();
    }

    /** Waits until no submitted append is queued or being written; false if that took longer than {@code timeout}. */
    public boolean awaitIdle(Duration timeout) throws InterruptedException {
        long deadline = System.nanoTime() + timeout.toNanos();
        while (inFlight.get() > 0) {
            if (System.nanoTime() >= deadline) return false;
            Thread.sleep(10);
        }
        return true;
    }

    private void run() {
        List<Pending> batch = new ArrayList<>(maxBatch);
        while (running) {
            try {
                Pending first = queue.poll(200, TimeUnit.MILLISECONDS);
                if (first == null) continue;
                batch.add(first);
                queue.drainTo(batch, maxBatch - 1);
                // Warm-up and real appends go to different tables, so in separate statements.
                List<Pending> real = new ArrayList<>(batch.size());
                List<Pending> warmup = new ArrayList<>();
                for (Pending p : batch) (p.warmup() ? warmup : real).add(p);
                if (!real.isEmpty()) write(real, false);
                if (!warmup.isEmpty()) write(warmup, true);
            } catch (InterruptedException e) {
                break;
            } finally {
                batch.clear();
            }
        }
        queue.forEach(p -> p.committed().completeExceptionally(new IngestUnavailableException("shutting down", null)));
    }

    private void write(List<Pending> batch, boolean warmup) {
        List<Append> appends = batch.stream().map(Pending::append).toList();
        RuntimeException failure = null;
        try {
            for (int attempt = 0; attempt < 2; attempt++) {
                try {
                    repository.insertBatch(appends, warmup);
                    batch.forEach(p -> p.committed().complete(null));
                    return;
                } catch (RuntimeException e) {
                    failure = e;
                }
            }
            log.warn("Failed to insert batch of {} appends", batch.size(), failure);
            var error = new IngestUnavailableException("database write failed", failure);
            batch.forEach(p -> p.committed().completeExceptionally(error));
        } finally {
            inFlight.addAndGet(-batch.size());
        }
    }

    @PreDestroy
    void stop() throws InterruptedException {
        running = false;
        writer.interrupt();
        writer.join(5000);
    }
}
