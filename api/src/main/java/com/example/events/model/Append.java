package com.example.events.model;

/** A validated append. {@code payload} is sorted ascending. */
public record Append(String eventId, String appendId, int[] payload) {}
