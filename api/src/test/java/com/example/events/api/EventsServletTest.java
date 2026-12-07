package com.example.events.api;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertNull;

import com.example.events.model.InvalidInputException;
import com.example.events.service.IngestUnavailableException;
import java.nio.charset.StandardCharsets;
import java.util.Optional;
import org.junit.jupiter.api.Test;
import org.springframework.mock.web.MockHttpServletRequest;
import org.springframework.mock.web.MockHttpServletResponse;

class EventsServletTest {
    private static final EventsServlet.LookupHandler NO_LOOKUP = (id, warmup) -> Optional.empty();
    private static final EventsServlet.AppendHandler NO_APPEND = (body, warmup) -> {};

    private static MockHttpServletResponse post(EventsServlet servlet, String body) throws Exception {
        var request = new MockHttpServletRequest("POST", "/events");
        if (body != null) request.setContent(body.getBytes(StandardCharsets.UTF_8));
        var response = new MockHttpServletResponse();
        servlet.service(request, response);
        return response;
    }

    /** GET with these decoded eventId values; in production Tomcat parses them from the query string. */
    private static MockHttpServletResponse get(EventsServlet servlet, String... eventIds) throws Exception {
        var request = new MockHttpServletRequest("GET", "/events");
        if (eventIds.length > 0) request.addParameter("eventId", eventIds);
        var response = new MockHttpServletResponse();
        servlet.service(request, response);
        return response;
    }

    @Test
    void postReturns202WithEmptyBodyAndPassesTheBody() throws Exception {
        byte[][] seen = new byte[1][];
        var servlet = new EventsServlet((body, warmup) -> {
            seen[0] = body;
            assertFalse(warmup);
        }, NO_LOOKUP);
        var response = post(servlet, "{\"x\":1}");
        assertEquals(202, response.getStatus());
        assertEquals(0, response.getContentAsByteArray().length);
        assertArrayEquals("{\"x\":1}".getBytes(StandardCharsets.UTF_8), seen[0]);
    }

    @Test
    void postMapsInvalidInputTo400AndUnavailableTo503() throws Exception {
        var invalid = new EventsServlet((body, warmup) -> { throw new InvalidInputException("bad"); }, NO_LOOKUP);
        assertEquals(400, post(invalid, "").getStatus());
        var unavailable = new EventsServlet(
                (body, warmup) -> { throw new IngestUnavailableException("down", null); }, NO_LOOKUP);
        assertEquals(503, post(unavailable, "{}").getStatus());
    }

    @Test
    void emptyBodyReachesValidationAsEmptyArray() throws Exception {
        int[] length = {-1};
        var servlet = new EventsServlet((body, warmup) -> length[0] = body.length, NO_LOOKUP);
        post(servlet, null);
        assertEquals(0, length[0]);
    }

    @Test
    void getReturnsJsonOr404() throws Exception {
        byte[] json = "{\"eventId\":\"e\",\"payload\":[1]}".getBytes(StandardCharsets.UTF_8);
        var servlet = new EventsServlet(NO_APPEND, (id, warmup) -> "e".equals(id) ? Optional.of(json) : Optional.empty());
        var found = get(servlet, "e");
        assertEquals(200, found.getStatus());
        assertEquals("application/json", found.getContentType());
        assertArrayEquals(json, found.getContentAsByteArray());
        assertEquals(404, get(servlet, "other").getStatus());
    }

    @Test
    void getRejectsMissingRepeatedAndInvalidIds() throws Exception {
        var servlet = new EventsServlet(NO_APPEND, (id, warmup) -> {
            if (id.isEmpty()) throw new InvalidInputException("empty");
            return Optional.of(new byte[0]);
        });
        assertEquals(400, get(servlet).getStatus());
        assertEquals(400, get(servlet, "a", "a").getStatus());
        assertEquals(400, get(servlet, "").getStatus());
    }

    @Test
    void otherMethodsGet405() throws Exception {
        var servlet = new EventsServlet(NO_APPEND, NO_LOOKUP);
        var response = new MockHttpServletResponse();
        servlet.service(new MockHttpServletRequest("PUT", "/events"), response);
        assertEquals(405, response.getStatus());
        assertNull(response.getHeader("Location"));
    }
}
