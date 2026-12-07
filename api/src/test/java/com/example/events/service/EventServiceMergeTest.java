package com.example.events.service;

import static org.junit.jupiter.api.Assertions.assertArrayEquals;

import com.example.events.model.PayloadRow;
import java.util.List;
import org.junit.jupiter.api.Test;

class EventServiceMergeTest {
    @Test
    void mergesNewRowsIntoSortedBase() {
        int[] merged = EventService.merge(new int[] {-3, 2, 10},
                List.of(new PayloadRow(4, new int[] {2, 5}), new PayloadRow(5, new int[] {-7, 10, 11})));
        assertArrayEquals(new int[] {-7, -3, 2, 2, 5, 10, 10, 11}, merged);
    }

    @Test
    void emptyBase() {
        assertArrayEquals(new int[] {1, 2}, EventService.merge(new int[0], List.of(new PayloadRow(1, new int[] {2, 1}))));
    }
}
