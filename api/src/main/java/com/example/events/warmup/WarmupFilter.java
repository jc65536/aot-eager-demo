package com.example.events.warmup;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;

/**
 * While warm-up runs, answers 503 to every {@code /events} request except the API's own warm-up traffic,
 * which it marks so its appends and lookups use the warm-up table. Real traffic is therefore never
 * stored where warm-up cleanup would delete it. After warm-up, it passes everything through unmarked.
 */
@Component
class WarmupFilter extends OncePerRequestFilter {
    private final WarmupGate gate;

    WarmupFilter(WarmupGate gate) {
        this.gate = gate;
    }

    @Override
    protected void doFilterInternal(HttpServletRequest request, HttpServletResponse response, FilterChain chain)
            throws ServletException, IOException {
        if (gate.isWarming() && request.getRequestURI().startsWith("/events")) {
            if (!isLoopback(request.getRemoteAddr()) || !gate.token().equals(request.getHeader(WarmupGate.TOKEN_HEADER))) {
                response.setStatus(HttpServletResponse.SC_SERVICE_UNAVAILABLE);
                response.setHeader("Retry-After", "1");
                return;
            }
            request.setAttribute(WarmupGate.ATTRIBUTE, Boolean.TRUE);
        }
        chain.doFilter(request, response);
    }

    private static boolean isLoopback(String address) {
        return "127.0.0.1".equals(address) || "0:0:0:0:0:0:0:1".equals(address) || "::1".equals(address);
    }
}
