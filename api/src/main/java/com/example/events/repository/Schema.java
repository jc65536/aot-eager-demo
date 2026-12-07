package com.example.events.repository;

import java.sql.Statement;
import org.springframework.jdbc.core.JdbcTemplate;

/**
 * The {@code appends} table, one row per append. The API calls {@link #ensure} at startup; an advisory
 * lock serializes concurrent initialization, and the DDL is idempotent.
 */
public final class Schema {
    private static final long INIT_LOCK = 0x6576656e7473L; // "events"

    private static final String[] DDL = {
        """
        CREATE TABLE IF NOT EXISTS appends (
            seq         bigint GENERATED ALWAYS AS IDENTITY,
            event_id    text    NOT NULL,
            append_id   text    NOT NULL,
            payload     int[]   NOT NULL,
            PRIMARY KEY (event_id, append_id)
        )""",
        "CREATE INDEX IF NOT EXISTS appends_event_seq ON appends (event_id, seq)",
    };

    private Schema() {}

    public static void ensure(JdbcTemplate jdbc) {
        jdbc.execute((java.sql.Connection connection) -> {
            boolean autoCommit = connection.getAutoCommit();
            connection.setAutoCommit(false);
            try (Statement statement = connection.createStatement()) {
                statement.execute("SELECT pg_advisory_xact_lock(" + INIT_LOCK + ")");
                for (String ddl : DDL) {
                    statement.execute(ddl);
                }
                connection.commit();
            } catch (Exception e) {
                connection.rollback();
                throw e;
            } finally {
                connection.setAutoCommit(autoCommit);
            }
            return null;
        });
    }
}
