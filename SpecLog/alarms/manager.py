"""Alarm changes commit in the same transaction as their source readings."""

from contextlib import closing
from dataclasses import replace
from pathlib import Path
import sqlite3
import time

from .rules import AlarmState

SCHEMA = """
CREATE TABLE IF NOT EXISTS alarm_state (
    channel_id INTEGER PRIMARY KEY REFERENCES channels(id),
    level INTEGER NOT NULL, reason TEXT NOT NULL, pending TEXT NOT NULL,
    since INTEGER NOT NULL, previous REAL, timestamp INTEGER NOT NULL,
    event_id INTEGER
);
CREATE TABLE IF NOT EXISTS alarm_events (
    id INTEGER PRIMARY KEY, channel_id INTEGER NOT NULL REFERENCES channels(id),
    timestamp INTEGER NOT NULL, kind TEXT NOT NULL, level INTEGER NOT NULL,
    reason TEXT NOT NULL, value REAL, acknowledged_at INTEGER
);
CREATE INDEX IF NOT EXISTS alarm_event_time ON alarm_events(timestamp);
"""


class AlarmManager:
    def process(self, db, batch, ids, commands):
        readings, events = [], []
        configured = set(ids.values())
        for channel, level in db.execute("SELECT channel_id,level FROM alarm_state").fetchall():
            if channel not in configured:
                if level:
                    db.execute(
                        "INSERT INTO alarm_events(channel_id,timestamp,kind,level,reason) "
                        "VALUES(?,?,'retired',0,'channel removed')", (channel, batch.timestamp)
                    )
                db.execute("DELETE FROM alarm_state WHERE channel_id=?", (channel,))
        for reading in batch.readings:
            key = reading.device, reading.name
            channel = ids[key]
            row = db.execute(
                "SELECT level,reason,pending,since,previous,timestamp,event_id "
                "FROM alarm_state WHERE channel_id=?", (channel,)
            ).fetchone()
            state = AlarmState(*row[:-1]) if row else AlarmState()
            event_id = row[-1] if row else None
            previous = state.reason
            if state.evaluate(reading, commands[key[0]][key[1]], batch.timestamp):
                kind = ("recovered", "warning", "alarm")[state.level]
                reason = state.reason or previous
                event_id = db.execute(
                    "INSERT INTO alarm_events(channel_id,timestamp,kind,level,reason,value) "
                    "VALUES(?,?,?,?,?,?)",
                    (channel, batch.timestamp, kind, state.level, reason, reading.value)
                ).lastrowid
                events.append(f"{reading.device}.{reading.name} {kind} ({reason}) {reading.text}")
            db.execute(
                "INSERT OR REPLACE INTO alarm_state VALUES(?,?,?,?,?,?,?,?)",
                (channel, state.level, state.reason, state.pending, state.since,
                 state.previous, state.timestamp, event_id)
            )
            readings.append(replace(reading, warning=state.level))
        return replace(batch, readings=tuple(readings)), events


class AlarmHistory:
    def __init__(self, path):
        self.path = Path(path)

    def recent(self, limit=200, active=False):
        if not self.path.exists():
            return []
        with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            if not db.execute("SELECT 1 FROM sqlite_master WHERE name='alarm_events'").fetchone():
                return []
            return [dict(row) for row in db.execute(
                """SELECT e.id,e.timestamp,d.name AS device,c.name AS channel,
                          e.kind,e.reason,e.value,e.acknowledged_at,
                          CASE WHEN s.level>0 THEN 1 ELSE 0 END AS active
                   FROM alarm_events e JOIN channels c ON c.id=e.channel_id
                   JOIN devices d ON d.id=c.device_id
                   LEFT JOIN alarm_state s ON s.channel_id=c.id AND s.event_id=e.id
                   WHERE (?=0 OR s.level>0) ORDER BY e.id DESC LIMIT ?""",
                (int(active), limit)
            )]

    def acknowledge(self, event_id):
        with closing(sqlite3.connect(self.path, timeout=1)) as db, db:
            return db.execute(
                """UPDATE alarm_events SET acknowledged_at=?
                   WHERE id=? AND acknowledged_at IS NULL
                     AND id IN (SELECT event_id FROM alarm_state WHERE level>0)""",
                (time.time_ns() // 1000000, event_id)
            ).rowcount == 1
