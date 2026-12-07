package com.example.events.repository;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;
import static org.junit.jupiter.api.Assertions.assertEquals;

import org.junit.jupiter.api.Test;

class PgArraysTest {
    @Test
    void roundTrips() {
        int[] values = {Integer.MIN_VALUE, -1, 0, 7, Integer.MAX_VALUE};
        assertEquals("{-2147483648,-1,0,7,2147483647}", PgArrays.toLiteral(values));
        assertArrayEquals(values, PgArrays.parse(PgArrays.toLiteral(values)));
        assertArrayEquals(new int[] {5}, PgArrays.parse("{5}"));
        assertArrayEquals(new int[0], PgArrays.parse("{}"));
    }
}
