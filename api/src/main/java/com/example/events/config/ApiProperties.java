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
     * Startup: the API reports healthy (and admits other traffic) only once the JIT goes quiet. With warm-up
     * enabled it sends itself traffic until then; without, it only waits, so the compiles queued at startup
     * (such as the AOT cache's eager compiles) finish before real traffic. See
     * {@link com.example.events.warmup.JitWarmup}.
     *
     * @param enabled send warm-up traffic
     * @param concurrency warm-up requests in flight at once
     * @param eagerClasses first initialize every class this JVM loaded from the AOT cache, as logged in
     *     {@code eagerClassesFile} (its {@code -Xlog:class+load} output, enabled by entrypoint.sh), so the
     *     cache's eager compiles that wait on them can be queued
     */
    public record Warmup(
            @DefaultValue("true") boolean enabled,
            @DefaultValue("1s") Duration round,
            @DefaultValue("90s") Duration max,
            @DefaultValue("3") int minRounds,
            @DefaultValue("0.05") double quietFraction,
            @DefaultValue("16") int concurrency,
            @DefaultValue("false") boolean eagerClasses,
            @DefaultValue("/tmp/class-load.log") String eagerClassesFile) {}
}
