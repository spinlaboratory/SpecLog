"""Transactional sample writer and read-only monitor queries."""

from contextlib import closing
from datetime import datetime, timedelta
from itertools import groupby
from pathlib import Path
import sqlite3
import time

from ..alarms import manager as alarms
from .schema import SCHEMA

DATABASE = "speclog.sqlite"
EPOCH = datetime(1970, 1, 1)


class SQLiteStorage:
    def __init__(self, path, config):
        self.path = Path(path)
        self.db = sqlite3.connect(self.path, timeout=5)
        try:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.executescript(SCHEMA + alarms.SCHEMA + """
                CREATE TABLE IF NOT EXISTS replayed(token TEXT PRIMARY KEY);
                CREATE INDEX IF NOT EXISTS batch_time ON batches(timestamp);
            """)
            self.alarms = alarms.AlarmManager()
            self.commands = config.commands
            self.channel_ids = {}
            with self.db:
                self._register(config)
        except Exception:
            self.close()
            raise

    def _register(self, config):
        for name, settings in config.devices.items():
            address = settings["address"]
            if settings["protocol"].lower() == "ethernet" and address and settings.get("port"):
                host = f"[{address}]" if ":" in address else address
                address = f"{host}:{settings['port']}"
            self.db.execute(
                """INSERT INTO devices(name,protocol,address) VALUES(?,?,?)
                   ON CONFLICT(name) DO UPDATE SET protocol=excluded.protocol,
                       address=excluded.address""",
                (name, settings["protocol"], address),
            )
            device_id = self.db.execute(
                "SELECT id FROM devices WHERE name=?", (name,)
            ).fetchone()[0]
            for channel, info in config.commands[name].items():
                self.db.execute(
                    """INSERT INTO channels(device_id,name,alias,unit) VALUES(?,?,?,?)
                       ON CONFLICT(device_id,name) DO UPDATE SET
                           alias=excluded.alias, unit=excluded.unit""",
                    (device_id, channel, info.get("alias"), info.get("unit")),
                )
                self.channel_ids[name, channel] = self.db.execute(
                    "SELECT id FROM channels WHERE device_id=? AND name=?",
                    (device_id, channel),
                ).fetchone()[0]

    def write(self, batch, replay=None):
        local = datetime.fromtimestamp(batch.timestamp / 1000)
        # Preserve the monitor's local wall-clock axis, including for legacy CSV.
        seconds = int((local - EPOCH).total_seconds())
        with self.db:
            ids, commands = self.channel_ids, self.commands
            if replay is not None:
                token, ids, commands = replay
                if not self.db.execute("INSERT OR IGNORE INTO replayed VALUES(?)", (token,)).rowcount:
                    return None
            else:
                self.db.execute("BEGIN IMMEDIATE")
            batch, events = self.alarms.process(self.db, batch, ids, commands)
            batch_id = self.db.execute(
                "INSERT INTO batches(timestamp,local_seconds) VALUES(?,?)",
                (batch.timestamp, seconds),
            ).lastrowid
            self.db.executemany(
                """INSERT INTO measurements
                   (batch_id,channel_id,timestamp,value,quality,warning,display_value)
                   VALUES(?,?,?,?,?,?,?)""",
                ((batch_id, ids[m.device, m.name], batch.timestamp,
                  m.value, m.quality.value, m.warning, m.text) for m in batch.readings),
            )
        self.saved_batch, self.events = batch, events
        return batch_id

    def close(self):
        self.db.close()


class SQLiteReader:
    """Read committed batches without sharing connections across Qt threads."""

    def __init__(self, path, labels):
        self.path = Path(path)
        self.labels = labels

    def _open(self):
        return sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)

    def has_recent_sample(self, interval):
        try:
            with closing(self._open()) as db:
                latest = db.execute("SELECT timestamp FROM batches ORDER BY id DESC LIMIT 1").fetchone()
            return bool(latest and time.time() - latest[0] / 1000 <= max(5, float(interval) * 2.5))
        except sqlite3.Error:
            return False

    def exports(self):
        with closing(self._open()) as db:
            return {name for name, in db.execute("SELECT filename FROM exports")}

    def status(self, batch_id):
        """Return the quality and warning captured with each live reading."""
        with closing(self._open()) as db:
            return {
                self.labels.get((device, name), f"{device}.{name}"): (quality, warning)
                for device, name, quality, warning in db.execute(
                    """SELECT d.name,c.name,m.quality,m.warning FROM measurements m
                       JOIN channels c ON c.id=m.channel_id
                       JOIN devices d ON d.id=c.device_id WHERE m.batch_id=?""",
                    (batch_id,),
                )
            }

    def count(self, start, end):
        with closing(self._open()) as db:
            return db.execute(
                "SELECT COUNT(*) FROM batches WHERE local_seconds BETWEEN ? AND ?",
                (start if start is not None else -(2**63),
                 end if end is not None else 2**63 - 1),
            ).fetchone()[0]

    def rows(self, *, after=None, limit=None, start=None, end=None):
        """Yield (batch id, local axis seconds, date, time, payload)."""
        params = []
        if after is not None:
            select = "SELECT * FROM batches WHERE id > ? ORDER BY id"
            params.append(after)
            if limit is not None:
                select += " LIMIT ?"
                params.append(limit)
        elif limit is not None:
            select = "SELECT * FROM batches ORDER BY id DESC LIMIT ?"
            params.append(limit)
        else:
            select = "SELECT * FROM batches WHERE 1"
            if start is not None:
                select += " AND local_seconds >= ?"
                params.append(start)
            if end is not None:
                select += " AND local_seconds <= ?"
                params.append(end)
        order = "b.id" if after is not None or limit is not None else "b.local_seconds,b.id"
        with closing(self._open()) as db:
            db.execute("BEGIN")
            keys = {
                cid: self.labels.get((device, name), f"{device}.{name}")
                for cid, device, name in db.execute(
                    "SELECT c.id,d.name,c.name FROM channels c JOIN devices d ON d.id=c.device_id"
                )
            }
            cursor = db.execute(
                f"""SELECT b.id,b.local_seconds,m.channel_id,m.display_value
                    FROM ({select}) b LEFT JOIN measurements m ON m.batch_id=b.id
                    ORDER BY {order}""", params
            )
            for (bid, seconds), group in groupby(cursor, key=lambda row: row[:2]):
                moment = EPOCH + timedelta(seconds=seconds)
                payload = {keys[cid]: text for _, _, cid, text in group if cid is not None}
                yield bid, seconds, str(moment.date()), str(moment.time()), payload
