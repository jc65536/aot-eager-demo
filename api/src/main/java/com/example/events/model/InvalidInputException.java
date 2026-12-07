package com.example.events.model;

/** Request body or parameter violates the API contract; mapped to 400. */
public class InvalidInputException extends RuntimeException {
    public InvalidInputException(String message) {
        super(message, null, false, false);
    }
}
