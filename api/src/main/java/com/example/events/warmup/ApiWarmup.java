package com.example.events.warmup;

import com.example.events.config.ApiProperties;
import com.example.events.repository.EventRepository;
import com.example.events.service.EventService;
import com.example.events.service.IngestBatcher;
import java.io.IOException;
import java.net.URI;
import java.nio.file.Path;
import java.time.Duration;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.core.env.Environment;
import org.springframework.stereotype.Component;

/**
 * Startup for the API, once the server is listening and while the {@link WarmupGate} is closed:
 * <ol>
 *   <li>optionally initializes the classes the AOT training run initialized ({@link EagerClassInit});
 *   <li>waits until the JIT goes quiet ({@link JitWarmup}): with warm-up enabled, while sending itself
 *       {@link WarmupTraffic}; without, just waiting, so compiles queued at startup finish first;
 *   <li>cleans up, collects the startup's garbage and opens the gate.
 * </ol>
 */
@Component
class ApiWarmup {
    private static final Logger log = LoggerFactory.getLogger(ApiWarmup.class);

    private final WarmupGate gate;
    private final EventRepository repository;
    private final IngestBatcher batcher;
    private final EventService service;
    private final Environment environment;
    private final ApiProperties.Warmup config;

    ApiWarmup(WarmupGate gate, EventRepository repository, IngestBatcher batcher, EventService service,
            Environment environment, ApiProperties props) {
        this.gate = gate;
        this.repository = repository;
        this.batcher = batcher;
        this.service = service;
        this.environment = environment;
        this.config = props.warmup();
    }

    @EventListener(ApplicationReadyEvent.class)
    void start() {
        int port = Integer.parseInt(environment.getRequiredProperty("local.server.port"));
        Thread.ofPlatform().name("warmup").start(() -> run(URI.create("http://127.0.0.1:" + port + "/events")));
    }

    private void run(URI events) {
        JitWarmup.Result result = null;
        try {
            if (config.eagerClasses()) {
                try {
                    log.info("Eager class initialization: {}",
                            EagerClassInit.run(Path.of(config.eagerClassesFile()), ApiWarmup.class.getClassLoader()));
                } catch (IOException e) {
                    log.warn("Eager class initialization skipped: can't read {} (written by AOT training)",
                            config.eagerClassesFile(), e);
                }
            }
            var settings = new JitWarmup.Settings(config.round(), config.max(), config.minRounds(), config.quietFraction());
            if (config.enabled()) {
                repository.clearWarmupTable();
                var traffic = new WarmupTraffic(events, gate.token(), config.concurrency());
                result = JitWarmup.run(settings, traffic::run);
            } else {
                result = JitWarmup.run(settings, length -> {
                    Thread.sleep(length);
                    return 0;
                });
            }
        } catch (Exception e) {
            log.warn("Startup work failed; serving without it", e);
        } finally {
            finish(result);
        }
    }

    private void finish(JitWarmup.Result result) {
        // Warm-up appends are routed to the warm-up table when admitted, so opening early couldn't
        // misplace them; waiting just lets the cleanup below see all of them.
        try {
            if (!batcher.awaitIdle(Duration.ofSeconds(10))) log.warn("Warm-up appends still pending after 10 s");
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
        if (config.enabled()) {
            service.clearCache();
            try {
                repository.clearWarmupTable();
            } catch (RuntimeException e) {
                log.warn("Couldn't clear the warm-up table; it is cleared again at the next startup", e);
            }
        }
        // The warm-up leaves tens of thousands of requests' garbage in the heap, including the lookup
        // cache it just dropped. Collect it now, while real traffic still gets 503, so the first burst
        // doesn't start with a nearly full heap and take a long stop-the-world collection.
        long gcStart = System.nanoTime();
        System.gc();
        long gcMillis = (System.nanoTime() - gcStart) / 1_000_000;
        gate.open();
        log.info("Warm-up done, serving traffic: {}{}; post-warm-up GC took {} ms",
                config.enabled() ? "" : "no warm-up traffic; ", result == null ? "failed" : result, gcMillis);
    }
}
