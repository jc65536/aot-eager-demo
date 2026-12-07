package com.example.events.service;

import com.example.events.model.Append;
import com.example.events.model.InvalidInputException;
import com.fasterxml.jackson.core.StreamReadFeature;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.json.JsonMapper;
import java.io.IOException;
import java.util.Arrays;
import java.util.regex.Pattern;

/** Parses and validates request input against the API contract. */
public final class AppendValidator {
    private static final int MAX_EVENT_ID_CODE_POINTS = 256;
    private static final int MAX_READINGS = 256;
    private static final Pattern APPEND_ID = Pattern.compile("[A-Za-z0-9_-]{1,64}");

    // Floats as BigDecimal so integer-valued decimals (2.0, 1e2, -0.0) are checked exactly;
    // duplicate keys and trailing content are rejected rather than silently resolved.
    private static final ObjectMapper STRICT = JsonMapper.builder()
            .enable(StreamReadFeature.STRICT_DUPLICATE_DETECTION)
            .enable(DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS)
            .enable(DeserializationFeature.FAIL_ON_TRAILING_TOKENS)
            .build();

    private AppendValidator() {}

    /** Returns the append with its readings sorted ascending. */
    public static Append parseAppend(byte[] body) {
        if (body == null || body.length == 0) throw new InvalidInputException("empty body");
        JsonNode root;
        try {
            root = STRICT.readTree(body);
        } catch (IOException e) {
            throw new InvalidInputException("malformed JSON");
        }
        if (root == null || !root.isObject()) throw new InvalidInputException("body must be a JSON object");

        JsonNode eventId = root.get("eventId");
        if (eventId == null || !eventId.isTextual()) throw new InvalidInputException("eventId must be a string");
        validateEventId(eventId.textValue());

        JsonNode appendId = root.get("appendId");
        if (appendId == null || !appendId.isTextual() || !APPEND_ID.matcher(appendId.textValue()).matches()) {
            throw new InvalidInputException("appendId must be 1-64 of [A-Za-z0-9_-]");
        }

        JsonNode payload = root.get("payload");
        if (payload == null || !payload.isArray() || payload.isEmpty() || payload.size() > MAX_READINGS) {
            throw new InvalidInputException("payload must be an array of 1-256 integers");
        }
        int[] readings = new int[payload.size()];
        for (int i = 0; i < readings.length; i++) {
            readings[i] = toInt(payload.get(i));
        }
        Arrays.sort(readings);
        return new Append(eventId.textValue(), appendId.textValue(), readings);
    }

    /** 1-256 Unicode code points, no NUL. Unpaired surrogates aren't code points and can't be stored as UTF-8. */
    public static void validateEventId(String eventId) {
        if (eventId == null || eventId.isEmpty()) throw new InvalidInputException("eventId is empty");
        int codePoints = 0;
        for (int i = 0; i < eventId.length(); codePoints++) {
            if (codePoints == MAX_EVENT_ID_CODE_POINTS) throw new InvalidInputException("eventId too long");
            char c = eventId.charAt(i);
            if (c == '\0') throw new InvalidInputException("eventId contains NUL");
            if (Character.isHighSurrogate(c) && i + 1 < eventId.length()
                    && Character.isLowSurrogate(eventId.charAt(i + 1))) {
                i += 2;
            } else if (Character.isSurrogate(c)) {
                throw new InvalidInputException("eventId contains an unpaired surrogate");
            } else {
                i++;
            }
        }
    }

    private static int toInt(JsonNode reading) {
        if (reading.isIntegralNumber() && reading.canConvertToInt()) {
            return reading.intValue();
        }
        if (reading.isFloatingPointNumber()) {
            try {
                return reading.decimalValue().intValueExact(); // -0.0 -> 0; fractions and overflow throw
            } catch (ArithmeticException e) {
                // fall through
            }
        }
        throw new InvalidInputException("payload values must be signed 32-bit integers");
    }
}
