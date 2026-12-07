package com.example.events.api;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertThrows;

import com.example.events.model.InvalidInputException;
import java.io.ByteArrayInputStream;
import java.io.FilterInputStream;
import java.io.IOException;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import org.junit.jupiter.api.Test;

class RequestBodyTest {
    private static final byte[] BODY = "{\"eventId\":\"e\",\"appendId\":\"a\",\"payload\":[1,2,3]}"
            .getBytes(StandardCharsets.UTF_8);

    /** Returns at most 3 bytes per read, like a body arriving in several network packets. */
    private static InputStream trickle(byte[] bytes) {
        return new FilterInputStream(new ByteArrayInputStream(bytes)) {
            @Override
            public int read(byte[] b, int off, int len) throws IOException {
                return super.read(b, off, Math.min(len, 3));
            }
        };
    }

    @Test
    void readsExactlyContentLength() throws IOException {
        assertArrayEquals(BODY, RequestBody.read(trickle(BODY), BODY.length));
    }

    @Test
    void emptyBodyWithZeroLength() throws IOException {
        assertEquals(0, RequestBody.read(new ByteArrayInputStream(new byte[0]), 0).length);
    }

    @Test
    void bodyShorterThanContentLengthIsInvalid() {
        assertThrows(InvalidInputException.class, () -> RequestBody.read(trickle(BODY), BODY.length + 10));
    }

    @Test
    void contentLengthOverTheLimitIsInvalidWithoutReading() {
        InputStream unread = new InputStream() {
            @Override
            public int read() {
                throw new AssertionError("must not read");
            }
        };
        assertThrows(InvalidInputException.class, () -> RequestBody.read(unread, RequestBody.MAX_BYTES + 1L));
    }

    @Test
    void withoutContentLengthReadsToEnd() throws IOException {
        assertArrayEquals(BODY, RequestBody.read(trickle(BODY), -1));
        byte[] large = new byte[100_000];
        Arrays.fill(large, (byte) ' ');
        assertArrayEquals(large, RequestBody.read(new ByteArrayInputStream(large), -1));
    }

    @Test
    void withoutContentLengthBodyAtTheLimitIsAcceptedAndOverIsInvalid() throws IOException {
        assertEquals(RequestBody.MAX_BYTES,
                RequestBody.read(new ByteArrayInputStream(new byte[RequestBody.MAX_BYTES]), -1).length);
        assertThrows(InvalidInputException.class,
                () -> RequestBody.read(new ByteArrayInputStream(new byte[RequestBody.MAX_BYTES + 1]), -1));
    }
}
