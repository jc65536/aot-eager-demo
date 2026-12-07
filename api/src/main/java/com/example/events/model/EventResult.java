package com.example.events.model;

/** Accumulated sorted samples for one event; the JSON shape of a lookup response. */
public record EventResult(String eventId, int[] payload) {}
