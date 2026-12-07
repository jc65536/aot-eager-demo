package com.example.events.warmup;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertTrue;

import java.time.Duration;
import org.junit.jupiter.api.Test;

class JitWarmupTest {
    @Test
    void runsAtLeastMinRoundsAndCountsCalls() throws Exception {
        // Idle rounds compile nothing, so the JIT is quiet from the start: stops right after minRounds.
        var settings = new JitWarmup.Settings(Duration.ofMillis(20), Duration.ofSeconds(10), 3, 0.05);
        JitWarmup.Result result = JitWarmup.run(settings, length -> {
            Thread.sleep(length.toMillis());
            return 7;
        });
        assertTrue(result.settled());
        assertEquals(3, result.rounds());
        assertEquals(21, result.calls());
    }

    @Test
    void stopsAtTheTimeLimitWhenNeverQuiet() throws Exception {
        // quietFraction below zero can never be met, so only the time limit ends it.
        var settings = new JitWarmup.Settings(Duration.ofMillis(10), Duration.ofMillis(100), 1, -1);
        JitWarmup.Result result = JitWarmup.run(settings, length -> {
            Thread.sleep(length.toMillis());
            return 1;
        });
        assertTrue(!result.settled());
        assertTrue(result.elapsedMillis() >= 100);
        assertEquals(result.rounds(), result.calls());
    }
}
