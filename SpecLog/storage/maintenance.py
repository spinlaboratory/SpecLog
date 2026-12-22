"""Run database maintenance on a dedicated connection outside sampling."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from pathlib import Path
import re
import shutil
import sqlite3
import time
from uuid import uuid4


class Maintenance:
    def __init__(self, path, settings, logger):
        self.path = Path(path)
        self.settings = settings
        self.logger = logger
        self.pool = ThreadPoolExecutor(max_workers=1)
        self.job = None
        self.next_check = 0
        self.low_space = False
        self.checked_day = None

    def tick(self):
        now = time.monotonic()
        if now < self.next_check or self.job and not self.job.done():
            return
        self.next_check = now + 60
        self.job = self.pool.submit(self.check)

    def check(self):
        try:
            minimum = int(self.settings.get("disk_warning_mb", 1024))
            free = shutil.disk_usage(self.path.parent).free
            low = free < minimum * 1024**2
            if low != self.low_space:
                self.logger.warning("Storage %s (%d MiB available)",
                                    "low" if low else "recovered", free // 1024**2)
                self.low_space = low
            day = datetime.now().strftime("%Y%m%d")
            if self.checked_day == day or low:
                return
            with closing(sqlite3.connect(self.path, timeout=5)) as db:
                db.execute("PRAGMA foreign_keys=ON")
                if db.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise RuntimeError("Primary database failed quick_check")
                copies = int(self.settings.get("backup_copies", 7))
                if copies:
                    if free < self.path.stat().st_size + minimum * 1024**2:
                        self.logger.warning("Insufficient backup space, skipping retention")
                        return
                    self.snapshot(db, day, copies)
                self.checked_day = day
        except Exception:
            self.logger.exception("SpecLog database maintenance failed")

    def snapshot(self, db, day, copies):
        directory = self.path.parent / "backups"
        directory.mkdir(exist_ok=True)
        db.execute("CREATE TABLE IF NOT EXISTS backups(day TEXT PRIMARY KEY, filename TEXT)")
        # Preserve the pre-retention snapshot across same-day restarts.
        previous = db.execute("SELECT filename FROM backups WHERE day=?", (day,)).fetchone()
        if previous and (directory / previous[0]).is_file():
            return
        destination = directory / f"speclog-{day}-{uuid4().hex}.sqlite"
        temporary = directory / f"{uuid4().hex}.tmp"
        try:
            with closing(sqlite3.connect(temporary)) as backup:
                db.backup(backup, pages=128)
                if backup.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                    raise RuntimeError("Backup failed integrity_check")
                last = backup.execute("SELECT max(id) FROM batches").fetchone()[0]
            temporary.replace(destination)
        finally:
            temporary.unlink(missing_ok=True)
        with db:
            db.execute("INSERT OR REPLACE INTO backups VALUES(?,?)", (day, destination.name))
            stale = db.execute("SELECT day,filename FROM backups ORDER BY day DESC LIMIT -1 OFFSET ?",
                               (copies,)).fetchall()
            for date, name in stale:
                if re.fullmatch(r"speclog-[0-9]{8}-[0-9a-f]{32}\.sqlite", name):
                    (directory / name).unlink(missing_ok=True)
                    db.execute("DELETE FROM backups WHERE day=?", (date,))
        days = int(self.settings.get("retention_days", 0))
        if days and last:
            cutoff = int((time.time() - days * 86400) * 1000)
            # Preserve the newest ID so SQLite cannot reuse a live monitor cursor.
            while True:
                with db:
                    ids = db.execute(
                        "SELECT id FROM batches WHERE timestamp<? AND id<? LIMIT 500",
                        (cutoff, last)
                    ).fetchall()
                    if not ids:
                        break
                    db.executemany("DELETE FROM measurements WHERE batch_id=?", ids)
                    db.executemany("DELETE FROM batches WHERE id=?", ids)

    def close(self):
        self.pool.shutdown()
