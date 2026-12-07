package com.example.events.config;

import java.time.Duration;
import org.springframework.boot.context.properties.ConfigurationProperties;
import org.springframework.boot.context.properties.bind.DefaultValue;

@ConfigurationProperties("api")
public record ApiProperties(
        @DefaultValue Ingest ingest,
        @DefaultValue Lookup lookup,
        @DefaultValue Warmup warmup) {

    /**
     * Group-commit writer.
     *
     * @param maxBatch appends per INSERT transaction
     * @param queueCapacity pending appends before new submissions get 503
     * @param ackTimeout how long a request waits for its commit before 503. Under overload, the number
     *     of requests in flight is roughly the arrival rate times this, so it bounds memory too. The
     *     append may still commit after a 503; the sender's retry is then a no-op.
     */
    public record Ingest(
            @DefaultValue("500") int maxBatch,
            @DefaultValue("20000") int queueCapacity,
            @DefaultValue("1s") Duration ackTimeout) {}

    /** @param cacheMaxBytes approximate heap budget for cached lookup results */
    public record Lookup(@DefaultValue("200000000") long cacheMaxBytes) {}

    /**
     * Startup warm-up: the API sends itself traffic until the JIT goes quiet, and reports healthy (and
     * admits other traffic) only after that. See {@link com.example.events.warmup.JitWarmup}.
     *
     * @param concurrency warm-up requests in flight at once
     */
    public record Warmup(
            @DefaultValue("true") boolean enabled,
            @DefaultValue("1s") Duration round,
            @DefaultValue("90s") Duration max,
            @DefaultValue("3") int minRounds,
            @DefaultValue("0.05") double quietFraction,
            @DefaultValue("16") int concurrency) {}
}
