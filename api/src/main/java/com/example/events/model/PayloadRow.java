package com.example.events.model;

/** One stored append's sorted payload, with its insertion sequence number. */
public record PayloadRow(long seq, int[] payload) {}
