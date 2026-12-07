package com.example.events.service;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import com.example.events.model.Append;
import com.example.events.model.InvalidInputException;
import java.nio.charset.StandardCharsets;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.ValueSource;

class AppendValidatorTest {
    private static Append parse(String json) {
        return AppendValidator.parseAppend(json.getBytes(StandardCharsets.UTF_8));
    }

    @Test
    void sortsReadingsAndNormalizesIntegerValuedDecimals() {
        Append a = parse("{\"eventId\":\"e\",\"appendId\":\"a\",\"payload\":[2.0,-0.0,-3.0,2,1e1],\"extra\":true}");
        assertArrayEquals(new int[] {-3, 0, 2, 2, 10}, a.payload());
    }

    @Test
    void acceptsBoundaries() {
        String eventId = "☀".repeat(256);
        Append a = parse("{\"eventId\":\"" + eventId + "\",\"appendId\":\"" + "a".repeat(64)
                + "\",\"payload\":[-2147483648,2147483647]}");
        assertEquals(eventId, a.eventId());
    }

    @ParameterizedTest
    @ValueSource(strings = {
        "",
        "[]",
        "{\"eventId\":\"e\",\"appendId\":\"a\",\"payload\":[1]} x",
        "{\"eventId\":\"e\",\"appendId\":\"a\",\"payload\":[1],\"payload\":[2]}",
        "{\"appendId\":\"a\",\"payload\":[1]}",
        "{\"eventId\":\"\",\"appendId\":\"a\",\"payload\":[1]}",
        "{\"eventId\":\"a\\u0000b\",\"appendId\":\"a\",\"payload\":[1]}",
        "{\"eventId\":\"\\ud800\",\"appendId\":\"a\",\"payload\":[1]}",
        "{\"eventId\":7,\"appendId\":\"a\",\"payload\":[1]}",
        "{\"eventId\":\"e\",\"appendId\":\"a b\",\"payload\":[1]}",
        "{\"eventId\":\"e\",\"appendId\":\"\",\"payload\":[1]}",
        "{\"eventId\":\"e\",\"appendId\":\"a\",\"payload\":[]}",
        "{\"eventId\":\"e\",\"appendId\":\"a\",\"payload\":[true]}",
        "{\"eventId\":\"e\",\"appendId\":\"a\",\"payload\":[1.5]}",
        "{\"eventId\":\"e\",\"appendId\":\"a\",\"payload\":[\"1\"]}",
        "{\"eventId\":\"e\",\"appendId\":\"a\",\"payload\":[null]}",
        "{\"eventId\":\"e\",\"appendId\":\"a\",\"payload\":[2147483648]}",
        "{\"eventId\":\"e\",\"appendId\":\"a\",\"payload\":[-2147483649]}",
        "{\"eventId\":\"e\",\"appendId\":\"a\",\"payload\":[1e10]}",
        "{\"eventId\":\"e\",\"appendId\":\"a\",\"payload\":1}",
    })
    void rejectsInvalidBodies(String json) {
        assertThrows(InvalidInputException.class, () -> parse(json));
    }

    @Test
    void rejectsTooLongIdsAndPayloads() {
        assertThrows(InvalidInputException.class,
                () -> parse("{\"eventId\":\"" + "x".repeat(257) + "\",\"appendId\":\"a\",\"payload\":[1]}"));
        assertThrows(InvalidInputException.class,
                () -> parse("{\"eventId\":\"e\",\"appendId\":\"" + "a".repeat(65) + "\",\"payload\":[1]}"));
        String readings = String.join(",", java.util.Collections.nCopies(257, "1"));
        assertThrows(InvalidInputException.class,
                () -> parse("{\"eventId\":\"e\",\"appendId\":\"a\",\"payload\":[" + readings + "]}"));
    }
}
