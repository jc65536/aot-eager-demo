package com.example.events.warmup;

import com.example.events.config.ApiProperties;
import jakarta.servlet.http.HttpServletRequest;
import java.util.UUID;
import org.springframework.boot.actuate.health.Health;
import org.springframework.boot.actuate.health.HealthIndicator;
import org.springframework.stereotype.Component;

/**
 * Whether startup warm-up is still running. While it is, the health check reports OUT_OF_SERVICE (so the
 * container isn't healthy yet), and {@link WarmupFilter} admits only warm-up requests to {@code /events}.
 */
@Component
public class WarmupGate implements HealthIndicator {
    /** Header carrying {@link #token()}; only honored from loopback, and only while warming. */
    public static final String TOKEN_HEADER = "X-Warmup-Token";

    static final String ATTRIBUTE = WarmupGate.class.getName() + ".warmup";

    private final String token = UUID.randomUUID().toString();
    private volatile boolean warming;

    public WarmupGate(ApiProperties props) {
        this.warming = props.warmup().enabled();
    }

    public boolean isWarming() {
        return warming;
    }

    /** A fresh random value per boot, so warm-up requests can't be forged from outside. */
    public String token() {
        return token;
    }

    /** True if {@link WarmupFilter} admitted this request as warm-up traffic. */
    public static boolean isWarmupRequest(HttpServletRequest request) {
        return Boolean.TRUE.equals(request.getAttribute(ATTRIBUTE));
    }

    void open() {
        warming = false;
    }

    @Override
    public Health health() {
        return warming ? Health.outOfService().withDetail("warmup", "in progress").build() : Health.up().build();
    }
}
