package com.example.events.api;

import com.example.events.model.InvalidInputException;
import com.example.events.service.IngestUnavailableException;
import com.example.events.warmup.WarmupGate;
import jakarta.servlet.http.HttpServlet;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import java.io.IOException;
import java.util.Optional;

/**
 * POST and GET {@code /events} as a plain servlet, registered directly with Tomcat (see
 * {@link EventsServletConfig}). This skips Spring MVC's DispatcherServlet, handler mapping, argument
 * resolution, message converters and ResponseEntity handling, which cost several times more CPU per
 * request than the work this endpoint does. Spring's filters (including the warm-up gate) still apply.
 *
 * <p>Error responses are bare status codes with no body, as before: 400 for input outside the contract,
 * 503 when an append can't be committed in time. Other methods get the servlet default 405.
 */
public class EventsServlet extends HttpServlet {
    /** Validates and durably stores one append; see {@link com.example.events.service.EventService#accept}. */
    @FunctionalInterface
    public interface AppendHandler {
        void accept(byte[] body, boolean warmup) throws InterruptedException;
    }

    /** JSON lookup result, empty for an unknown event; see {@link com.example.events.service.EventService#lookup}. */
    @FunctionalInterface
    public interface LookupHandler {
        Optional<byte[]> lookup(String eventId, boolean warmup);
    }

    private final transient AppendHandler appends;
    private final transient LookupHandler lookups;

    public EventsServlet(AppendHandler appends, LookupHandler lookups) {
        this.appends = appends;
        this.lookups = lookups;
    }

    /** Sensor append: 202 once durably stored (including retries), 400 for an invalid body. */
    @Override
    protected void doPost(HttpServletRequest request, HttpServletResponse response) throws IOException {
        try {
            byte[] body = RequestBody.read(request.getInputStream(), request.getContentLengthLong());
            appends.accept(body, WarmupGate.isWarmupRequest(request));
            response.setStatus(HttpServletResponse.SC_ACCEPTED);
        } catch (InvalidInputException e) {
            response.setStatus(HttpServletResponse.SC_BAD_REQUEST);
        } catch (IngestUnavailableException e) {
            response.setStatus(HttpServletResponse.SC_SERVICE_UNAVAILABLE);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            response.setStatus(HttpServletResponse.SC_SERVICE_UNAVAILABLE);
        }
    }

    /**
     * Dashboard lookup: 200 with sorted accumulated samples, 404 if unknown, 400 for a missing, repeated
     * or invalid eventId. Tomcat parses and decodes the query string (UTF-8, '+' as space); a parameter
     * it can't decode is dropped, so it counts as missing.
     */
    @Override
    protected void doGet(HttpServletRequest request, HttpServletResponse response) throws IOException {
        Optional<byte[]> json;
        try {
            String[] eventIds = request.getParameterValues("eventId");
            if (eventIds == null || eventIds.length != 1) throw new InvalidInputException("eventId must appear once");
            json = lookups.lookup(eventIds[0], WarmupGate.isWarmupRequest(request));
        } catch (InvalidInputException e) {
            response.setStatus(HttpServletResponse.SC_BAD_REQUEST);
            return;
        }
        if (json.isEmpty()) {
            response.setStatus(HttpServletResponse.SC_NOT_FOUND);
            return;
        }
        byte[] bytes = json.get();
        response.setStatus(HttpServletResponse.SC_OK);
        response.setContentType("application/json");
        response.setContentLength(bytes.length);
        response.getOutputStream().write(bytes);
    }
}
