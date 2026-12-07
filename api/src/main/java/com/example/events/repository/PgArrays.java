package com.example.events.repository;

import java.sql.PreparedStatement;
import java.sql.SQLException;
import java.util.List;
import java.util.function.Function;

/** Converts int[] to and from PostgreSQL array text ({@code {1,-2,3}}), avoiding boxed JDBC arrays. */
public final class PgArrays {
    private PgArrays() {}

    /** Binds one field of every row as a {@code text[]} parameter, for {@code unnest(?::text[], ...)} batches. */
    public static <T> void setTextArray(PreparedStatement ps, int index, List<T> rows, Function<T, String> field)
            throws SQLException {
        String[] values = new String[rows.size()];
        for (int i = 0; i < values.length; i++) {
            values[i] = field.apply(rows.get(i));
        }
        ps.setArray(index, ps.getConnection().createArrayOf("text", values));
    }

    public static String toLiteral(int[] values) {
        var sb = new StringBuilder(values.length * 6 + 2).append('{');
        for (int i = 0; i < values.length; i++) {
            if (i > 0) sb.append(',');
            sb.append(values[i]);
        }
        return sb.append('}').toString();
    }

    public static int[] parse(String literal) {
        int end = literal.length() - 1;
        if (end <= 1) return new int[0];
        int count = 1;
        for (int i = 1; i < end; i++) {
            if (literal.charAt(i) == ',') count++;
        }
        int[] out = new int[count];
        int n = 0;
        long value = 0;
        boolean negative = false;
        for (int i = 1; i <= end; i++) {
            char c = literal.charAt(i);
            if (c == ',' || i == end) {
                out[n++] = (int) (negative ? -value : value);
                value = 0;
                negative = false;
            } else if (c == '-') {
                negative = true;
            } else {
                value = value * 10 + (c - '0');
            }
        }
        return out;
    }
}
