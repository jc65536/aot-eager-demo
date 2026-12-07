package com.example.events.api;

import com.example.events.model.InvalidInputException;
import java.io.IOException;
import java.io.InputStream;
import java.util.Arrays;

/**
 * Reads a request body into an array of exactly its size.
 *
 * <p>{@code InputStream.readAllBytes()} (JDK 25, {@code InputStream.readNBytes}) allocates a 16 KiB scratch
 * array per call and then copies the bytes read into a right-sized one, so a 1-3 KB append cost ~18 KB of
 * garbage: about 30% of the API's allocations under load. With a Content-Length (the normal case), this
 * allocates only the body itself; without one (chunked), it grows a small buffer.
 */
final class RequestBody {
    /**
     * Largest body accepted, in bytes. The contract bounds the IDs (eventId at most 256 code points, at most
     * 12 bytes each as an escaped surrogate pair) and the payload (256 integers), but not the JSON as a
     * whole: whitespace, integer-valued decimals such as {@code 2.000} and additional properties are valid
     * and unbounded. So this is a memory guard far above any realistic append (~4 KB), not a contract limit.
     */
    static final int MAX_BYTES = 1 << 20;

    private static final int INITIAL_CHUNKED_BUFFER = 4096;

    private RequestBody() {}

    /**
     * @param contentLength the request's Content-Length, or -1 if unknown
     * @throws InvalidInputException if the body is larger than {@link #MAX_BYTES} or ends before Content-Length
     */
    static byte[] read(InputStream in, long contentLength) throws IOException {
        if (contentLength > MAX_BYTES) throw new InvalidInputException("body too large");
        if (contentLength >= 0) return readExactly(in, (int) contentLength);
        return readUntilEnd(in);
    }

    private static byte[] readExactly(InputStream in, int length) throws IOException {
        byte[] body = new byte[length];
        int read = 0;
        while (read < length) {
            int n = in.read(body, read, length - read);
            if (n < 0) throw new InvalidInputException("body shorter than Content-Length");
            read += n;
        }
        return body;
    }

    private static byte[] readUntilEnd(InputStream in) throws IOException {
        byte[] buffer = new byte[INITIAL_CHUNKED_BUFFER];
        int read = 0;
        while (true) {
            if (read == buffer.length) {
                if (buffer.length > MAX_BYTES) throw new InvalidInputException("body too large");
                buffer = Arrays.copyOf(buffer, Math.min(buffer.length * 2, MAX_BYTES + 1));
            }
            int n = in.read(buffer, read, buffer.length - read);
            if (n < 0) break;
            read += n;
        }
        if (read > MAX_BYTES) throw new InvalidInputException("body too large");
        return Arrays.copyOf(buffer, read);
    }
}
