"""SpecLog SQLite schema. Timestamps are UTC Unix milliseconds."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    protocol TEXT NOT NULL,
    address TEXT
);
CREATE TABLE IF NOT EXISTS channels (
    id INTEGER PRIMARY KEY,
    device_id INTEGER NOT NULL REFERENCES devices(id),
    name TEXT NOT NULL,
    alias TEXT,
    unit TEXT,
    UNIQUE(device_id, name)
);
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY,
    timestamp INTEGER NOT NULL,
    local_seconds INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS batch_local ON batches(local_seconds);
CREATE TABLE IF NOT EXISTS measurements (
    batch_id INTEGER NOT NULL REFERENCES batches(id),
    channel_id INTEGER NOT NULL REFERENCES channels(id),
    timestamp INTEGER NOT NULL,
    value REAL,
    quality TEXT NOT NULL CHECK(quality IN
        ('ok','timeout','disconnected','invalid_response','disabled','error')),
    warning INTEGER NOT NULL CHECK(warning BETWEEN 0 AND 2),
    display_value TEXT NOT NULL,
    PRIMARY KEY(batch_id, channel_id),
    CHECK ((quality = 'ok') = (value IS NOT NULL))
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS measurement_time ON measurements(timestamp);
CREATE INDEX IF NOT EXISTS channel_time ON measurements(channel_id, timestamp);
CREATE TABLE IF NOT EXISTS exports (
    filename TEXT PRIMARY KEY,
    layout TEXT NOT NULL
);
"""
