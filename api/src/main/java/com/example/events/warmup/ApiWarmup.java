package com.example.events.warmup;

import com.example.events.config.ApiProperties;
import com.example.events.repository.EventRepository;
import com.example.events.service.EventService;
import com.example.events.service.IngestBatcher;
import java.net.URI;
import java.time.Duration;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.boot.context.event.ApplicationReadyEvent;
import org.springframework.context.event.EventListener;
import org.springframework.core.env.Environment;
import org.springframework.stereotype.Component;

/**
 * Startup warm-up for the API: once the server is listening, sends itself {@link WarmupTraffic} until the
 * JIT goes quiet ({@link JitWarmup}), then cleans up, collects the warm-up's garbage and opens the
 * {@link WarmupGate}.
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
        if (!gate.isWarming()) return;
        int port = Integer.parseInt(environment.getRequiredProperty("local.server.port"));
        Thread.ofPlatform().name("warmup").start(() -> run(URI.create("http://127.0.0.1:" + port + "/events")));
    }

    private void run(URI events) {
        JitWarmup.Result result = null;
        try {
            repository.clearWarmupTable();
            var traffic = new WarmupTraffic(events, gate.token(), config.concurrency());
            var settings = new JitWarmup.Settings(config.round(), config.max(), config.minRounds(), config.quietFraction());
            result = JitWarmup.run(settings, traffic::run);
        } catch (Exception e) {
            log.warn("Warm-up failed; serving without it", e);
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
        service.clearCache();
        try {
            repository.clearWarmupTable();
        } catch (RuntimeException e) {
            log.warn("Couldn't clear the warm-up table; it is cleared again at the next startup", e);
        }
        // The warm-up leaves tens of thousands of requests' garbage in the heap, including the lookup
        // cache it just dropped. Collect it now, while real traffic still gets 503, so the first burst
        // doesn't start with a nearly full heap and take a long stop-the-world collection.
        long gcStart = System.nanoTime();
        System.gc();
        long gcMillis = (System.nanoTime() - gcStart) / 1_000_000;
        gate.open();
        log.info("Warm-up done, serving traffic: {}; post-warm-up GC took {} ms",
                result == null ? "no warm-up" : result, gcMillis);
    }
}
