package com.example.events.service;

/** The append could not be durably accepted right now; mapped to 503 so the sender retries. */
public class IngestUnavailableException extends RuntimeException {
    public IngestUnavailableException(String message, Throwable cause) {
        super(message, cause);
    }
}
