package com.example.events.warmup;

import java.net.URI;
import java.net.URLEncoder;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.UUID;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.ThreadLocalRandom;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReferenceArray;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/**
 * Warm-up traffic the API sends itself over HTTP, so the whole request path (Tomcat, Spring MVC,
 * validation, group commit, lookup and cache) runs exactly as for real clients. The mix resembles the
 * load test: payloads of 4-256 readings, four hot events plus distinct ones, reordered retries, lookups
 * of hot and recent events, and a few invalid requests and unknown IDs for the 400 and 404 paths.
 */
final class WarmupTraffic {
    private static final Logger log = LoggerFactory.getLogger(WarmupTraffic.class);
    private static final int[] SIZES = {4, 16, 64, 128, 256};
    private static final int HOT_EVENTS = 4;
    private static final int RECENT = 256;

    private record Sent(String eventId, String appendId, int[] payload) {}

    private final HttpClient http = HttpClient.newBuilder()
            .version(HttpClient.Version.HTTP_1_1)
            .connectTimeout(Duration.ofSeconds(2))
            .build();
    private final URI events;
    private final String token;
    private final int concurrency;
    private final String prefix = "warmup-" + UUID.randomUUID() + "-";
    private final AtomicLong appendIds = new AtomicLong();
    private final AtomicReferenceArray<Sent> recent = new AtomicReferenceArray<>(RECENT);
    private final AtomicLong unexpected = new AtomicLong();

    WarmupTraffic(URI events, String token, int concurrency) {
        this.events = events;
        this.token = token;
        this.concurrency = concurrency;
    }

    /** Sends requests from {@code concurrency} virtual threads for about {@code length}; returns the count. */
    long run(Duration length) throws InterruptedException {
        long end = System.nanoTime() + length.toNanos();
        AtomicLong calls = new AtomicLong();
        try (ExecutorService senders = Executors.newVirtualThreadPerTaskExecutor()) {
            for (int i = 0; i < concurrency; i++) {
                senders.submit(() -> {
                    while (System.nanoTime() < end) {
                        sendOne();
                        calls.incrementAndGet();
                    }
                    return null;
                });
            }
        }
        if (unexpected.get() > 0) log.debug("{} warm-up responses had an unexpected status", unexpected.get());
        return calls.get();
    }

    private void sendOne() throws InterruptedException {
        var random = ThreadLocalRandom.current();
        int pick = random.nextInt(100);
        try {
            if (pick < 55) {
                post(newAppend(random), 202);
            } else if (pick < 65) {
                Sent previous = recent.get(random.nextInt(RECENT));
                post(previous == null ? newAppend(random) : reversed(previous), 202);
            } else if (pick < 95) {
                Sent previous = recent.get(random.nextInt(RECENT));
                String eventId = pick < 80 || previous == null ? hotEvent(random) : previous.eventId();
                get(eventId, 200, 404);
            } else if (pick < 97) {
                get(prefix + "unknown-" + random.nextLong(), 404);
            } else {
                postRaw("{\"eventId\":\"" + prefix + "bad\",\"appendId\":\"a b\",\"payload\":[1.5]}", 400);
            }
        } catch (java.io.IOException e) {
            unexpected.incrementAndGet();
        }
    }

    private Sent newAppend(ThreadLocalRandom random) {
        String eventId = random.nextBoolean() ? hotEvent(random) : prefix + "load-" + appendIds.get();
        int[] payload = new int[SIZES[random.nextInt(SIZES.length)]];
        for (int i = 0; i < payload.length; i++) payload[i] = random.nextInt();
        var sent = new Sent(eventId, "a" + appendIds.incrementAndGet(), payload);
        recent.set(random.nextInt(RECENT), sent);
        return sent;
    }

    private String hotEvent(ThreadLocalRandom random) {
        return prefix + "hot-" + random.nextInt(HOT_EVENTS);
    }

    private static Sent reversed(Sent sent) {
        int[] payload = new int[sent.payload().length];
        for (int i = 0; i < payload.length; i++) payload[i] = sent.payload()[payload.length - 1 - i];
        return new Sent(sent.eventId(), sent.appendId(), payload);
    }

    private void post(Sent sent, int expected) throws java.io.IOException, InterruptedException {
        var json = new StringBuilder(sent.payload().length * 12 + 128)
                .append("{\"eventId\":\"").append(sent.eventId())
                .append("\",\"appendId\":\"").append(sent.appendId())
                .append("\",\"payload\":[");
        for (int i = 0; i < sent.payload().length; i++) {
            if (i > 0) json.append(',');
            json.append(sent.payload()[i]);
        }
        postRaw(json.append("]}").toString(), expected);
    }

    private void postRaw(String body, int expected) throws java.io.IOException, InterruptedException {
        send(request(events).header("Content-Type", "application/json")
                .POST(HttpRequest.BodyPublishers.ofString(body)).build(), expected, expected);
    }

    private void get(String eventId, int expected, int alsoOk) throws java.io.IOException, InterruptedException {
        URI uri = URI.create(events + "?eventId=" + URLEncoder.encode(eventId, StandardCharsets.UTF_8));
        send(request(uri).GET().build(), expected, alsoOk);
    }

    private void get(String eventId, int expected) throws java.io.IOException, InterruptedException {
        get(eventId, expected, expected);
    }

    private HttpRequest.Builder request(URI uri) {
        return HttpRequest.newBuilder(uri).timeout(Duration.ofSeconds(10)).header(WarmupGate.TOKEN_HEADER, token);
    }

    private void send(HttpRequest request, int expected, int alsoOk) throws java.io.IOException, InterruptedException {
        int status = http.send(request, HttpResponse.BodyHandlers.discarding()).statusCode();
        if (status != expected && status != alsoOk) unexpected.incrementAndGet();
    }
}
