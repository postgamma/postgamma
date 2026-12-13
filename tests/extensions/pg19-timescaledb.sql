DO $$
BEGIN
    CREATE EXTENSION timescaledb;
    CREATE TABLE pg19_readings (observed_at timestamptz NOT NULL, value integer);
    PERFORM create_hypertable('pg19_readings', by_range('observed_at', interval '1 day'));
    INSERT INTO pg19_readings VALUES ('2026-01-01 00:00+00', 1), ('2026-01-03 00:00+00', 2), ('2026-01-06 00:00+00', 3);
    IF (SELECT count(*) FROM show_chunks('pg19_readings')) <> 3
        OR (SELECT count(DISTINCT time_bucket('1 day', observed_at)) FROM pg19_readings) <> 3
        OR (SELECT sum(value) FROM pg19_readings) <> 6 THEN
        RAISE EXCEPTION 'Incorrect hypertable routing or bucket aggregation';
    END IF;
    IF (SELECT count(*) FROM drop_chunks('pg19_readings', older_than => timestamptz '2026-01-04 00:00+00')) <> 2
        OR current_setting('timescaledb.max_background_workers') <> '0' THEN
        RAISE EXCEPTION 'Incorrect foreground retention or background configuration';
    END IF;
END
$$;
