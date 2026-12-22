"""Incremental SQLite cache for efficient historical monitor queries."""

from contextlib import closing
import csv
import heapq
from datetime import datetime
import json
import math
from pathlib import Path
import sqlite3


class HistoryCache:
    def __init__(self, database_path):
        self.database_path = Path(database_path)

    def _connect(self):
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS files (
                path TEXT PRIMARY KEY,
                size INTEGER NOT NULL,
                mtime_ns INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS offsets (
                path TEXT PRIMARY KEY REFERENCES files(path),
                position INTEGER NOT NULL,
                row_number INTEGER NOT NULL,
                tail BLOB NOT NULL
            );
            CREATE TABLE IF NOT EXISTS log_rows (
                source_file TEXT NOT NULL,
                row_number INTEGER NOT NULL,
                timestamp INTEGER NOT NULL,
                date_text TEXT NOT NULL,
                time_text TEXT NOT NULL,
                payload TEXT NOT NULL,
                PRIMARY KEY (source_file, row_number)
            );
            CREATE INDEX IF NOT EXISTS log_rows_timestamp
                ON log_rows(timestamp);
            """
        )
        return connection

    def sync(self, files):
        """Import only files whose size or modification time has changed."""
        with closing(self._connect()) as connection, connection:
            for file_path in map(Path, files):
                try:
                    stat = file_path.stat()
                except OSError:
                    continue
                cached = connection.execute(
                    "SELECT size, mtime_ns FROM files WHERE path = ?",
                    (str(file_path),),
                ).fetchone()
                signature = (stat.st_size, stat.st_mtime_ns)
                if cached == signature:
                    continue
                self._sync_file(connection, file_path, signature, cached)

    def prune(self, existing_files):
        """Remove cached rows for log files that no longer exist."""
        existing = {str(Path(path)) for path in existing_files}
        with closing(self._connect()) as connection, connection:
            cached = connection.execute("SELECT path FROM files").fetchall()
            for (path,) in cached:
                if path not in existing:
                    connection.execute(
                        "DELETE FROM log_rows WHERE source_file = ?", (path,)
                    )
                    connection.execute("DELETE FROM offsets WHERE path = ?", (path,))
                    connection.execute("DELETE FROM files WHERE path = ?", (path,))

    def _sync_file(self, connection, file_path, signature, cached):
        """Index complete new lines. Rebuild truncated or replaced legacy files."""
        path = str(file_path)
        offset = connection.execute(
            "SELECT position,row_number,tail FROM offsets WHERE path=?", (path,)
        ).fetchone()
        with file_path.open("rb") as stream:
            header_line = stream.readline()
            if not header_line.endswith(b"\n"):
                return
            header = [x.strip() for x in next(csv.reader([header_line.decode("utf-8-sig")]))]
            append = False
            if cached and offset and signature[0] > cached[0]:
                position, number, tail = offset
                stream.seek(position - len(tail))
                append = stream.read(len(tail)) == tail
            if not append:
                connection.execute("DELETE FROM log_rows WHERE source_file=?", (path,))
                stream.seek(len(header_line))
                number = 0
            while stream.tell() < signature[0]:
                position = stream.tell()
                line = stream.readline(signature[0] - position)
                if not line.endswith(b"\n"):
                    stream.seek(position)
                    break
                number += 1
                fields = next(csv.reader([line.decode("utf-8", errors="replace")]))
                if len(fields) != len(header):
                    continue
                payload = dict(zip(header, (x.strip() for x in fields)))
                try:
                    date, clock = payload["Date"], payload["Time"]
                    stamp = datetime.strptime(f"{date} {clock}", "%Y-%m-%d %H:%M:%S")
                except (ValueError, KeyError):
                    continue
                seconds = int((stamp - datetime(1970, 1, 1)).total_seconds())
                connection.execute(
                    "INSERT INTO log_rows VALUES(?,?,?,?,?,?)",
                    (path, number, seconds, date, clock, json.dumps(payload)),
                )
            position = stream.tell()
            stream.seek(max(0, position - 256))
            tail = stream.read(min(256, position))
        connection.execute("INSERT OR REPLACE INTO files VALUES(?,?,?)", (path, *signature))
        connection.execute(
            "INSERT OR REPLACE INTO offsets VALUES(?,?,?,?)", (path, position, number, tail)
        )

    def query(self, start=None, end=None, max_points=4000, primary=None):
        return list(self.iter_rows(start, end, max_points, primary))

    def iter_rows(self, start=None, end=None, max_points=None, primary=None):
        """Stream originals for export or bounded envelopes for display."""
        clauses = []
        parameters = []
        if start is not None:
            clauses.append("timestamp >= ?")
            parameters.append(start)
        if end is not None:
            clauses.append("timestamp <= ?")
            parameters.append(end)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = (
            "SELECT timestamp, date_text, time_text, payload "
            f"FROM log_rows {where} ORDER BY timestamp"
        )

        with closing(self._connect()) as connection, connection:
            count = 0
            if max_points is not None:
                count = connection.execute(
                    f"SELECT COUNT(*) FROM log_rows {where}", parameters
                ).fetchone()[0]
            cursor = connection.execute(sql, parameters)
            rows = map(self._decode, cursor)
            if primary is not None:
                if max_points is not None:
                    count += primary.count(start, end)
                batches = primary.rows(start=start, end=end)
                rows = heapq.merge(rows, (row[1:] for row in batches), key=lambda row: row[0])
            if max_points is None or count <= max_points:
                yield from rows
                return

            bucket_size = max(1, math.ceil(count / max(1, max_points // 2)))
            bucket = []
            for row in rows:
                bucket.append(row)
                if len(bucket) >= bucket_size:
                    yield from self._bucket_envelope(bucket)
                    bucket = []
            if bucket:
                yield from self._bucket_envelope(bucket)

    @staticmethod
    def _decode(row):
        timestamp, date_text, time_text, payload = row
        return timestamp, date_text, time_text, json.loads(payload)

    @staticmethod
    def _bucket_envelope(rows):
        """Return two synthetic rows retaining each field's min/max."""
        if len(rows) <= 2:
            return rows
        numeric = {}
        text = {}
        for _timestamp, _date, _time, payload in rows:
            for name, value in payload.items():
                if name in {"Date", "Time"} or value == "nan":
                    continue
                try:
                    number = float(value)
                except (TypeError, ValueError):
                    text[name] = value
                else:
                    numeric.setdefault(name, []).append(number)

        first = rows[0]
        last = rows[-1]
        minimum = dict(text)
        maximum = dict(text)
        for name, values in numeric.items():
            minimum[name] = min(values)
            maximum[name] = max(values)
        minimum.update({"Date": first[1], "Time": first[2]})
        maximum.update({"Date": last[1], "Time": last[2]})
        return [
            (first[0], first[1], first[2], minimum),
            (last[0], last[1], last[2], maximum),
        ]
