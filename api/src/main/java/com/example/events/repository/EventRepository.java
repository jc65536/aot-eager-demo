package com.example.events.repository;

import static com.example.events.repository.PgArrays.setTextArray;

import com.example.events.model.Append;
import com.example.events.model.PayloadRow;
import java.util.List;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Repository;

/**
 * PostgreSQL access for the API: inserting appends and reading an event's payloads. One row per append;
 * the event's accumulated result is built on read.
 *
 * <p>Rows are inserted only by {@link com.example.events.service.IngestBatcher}'s single writer thread,
 * one transaction at a time, so {@code seq} values become visible in increasing order. The lookup cache
 * relies on this to fetch only rows with {@code seq} above what it has already seen.
 *
 * <p>Startup warm-up traffic uses {@code appends_warmup} instead: same columns and indexes, but unlogged,
 * so warm-up appends never mix with real data. It is truncated before and after each warm-up.
 */
@Repository
public class EventRepository {
    private static final String WARMUP_TABLE = """
            CREATE UNLOGGED TABLE IF NOT EXISTS appends_warmup
            (LIKE appends INCLUDING DEFAULTS INCLUDING IDENTITY INCLUDING INDEXES)""";

    private static final String INSERT = """
            INSERT INTO %s (event_id, append_id, payload)
            SELECT eid, aid, p::int[] FROM unnest(?::text[], ?::text[], ?::text[]) AS t(eid, aid, p)
            ON CONFLICT (event_id, append_id) DO NOTHING""";

    private static final String FIND_SINCE = """
            SELECT seq, payload::text FROM %s
            WHERE event_id = ? AND seq > ? ORDER BY seq""";

    private static final String INSERT_REAL = INSERT.formatted("appends");
    private static final String INSERT_WARMUP = INSERT.formatted("appends_warmup");
    private static final String FIND_SINCE_REAL = FIND_SINCE.formatted("appends");
    private static final String FIND_SINCE_WARMUP = FIND_SINCE.formatted("appends_warmup");

    private final JdbcTemplate jdbc;

    public EventRepository(JdbcTemplate jdbc) {
        this.jdbc = jdbc;
        Schema.ensure(jdbc);
        jdbc.execute(WARMUP_TABLE);
    }

    /**
     * Inserts appends in one statement; existing (eventId, appendId) pairs are left unchanged.
     *
     * @param warmup write to the warm-up table instead of the real one
     */
    public void insertBatch(List<Append> appends, boolean warmup) {
        jdbc.update(warmup ? INSERT_WARMUP : INSERT_REAL, ps -> {
            setTextArray(ps, 1, appends, Append::eventId);
            setTextArray(ps, 2, appends, Append::appendId);
            setTextArray(ps, 3, appends, a -> PgArrays.toLiteral(a.payload()));
        });
    }

    /** Payloads of one event with {@code seq > afterSeq}, in seq order, from the real or warm-up table. */
    public List<PayloadRow> findPayloadsSince(String eventId, long afterSeq, boolean warmup) {
        return jdbc.query(warmup ? FIND_SINCE_WARMUP : FIND_SINCE_REAL,
                (rs, i) -> new PayloadRow(rs.getLong(1), PgArrays.parse(rs.getString(2))),
                eventId, afterSeq);
    }

    public void clearWarmupTable() {
        jdbc.execute("TRUNCATE appends_warmup");
    }
}
