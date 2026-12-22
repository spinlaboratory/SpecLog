"""Retry temporary write failures in order, including after a process restart."""

from collections import deque
from dataclasses import asdict
import json
import os
import sqlite3
import time
from uuid import uuid4

from ..acquisition.measurement import Measurement, Quality, SampleBatch


class RetryBuffer:
    def __init__(self, storage, logger, on_commit):
        self.storage = storage
        self.logger = logger
        self.on_commit = on_commit
        self.directory = storage.path.parent / "pending"
        self.queue = deque((path, None) for path in sorted(self.directory.glob("*.json")))
        self.last_error = None

    def submit(self, batch):
        if not self.queue:
            try:
                self.storage.write(batch)
            except sqlite3.Error as exc:
                self.logger.error("Database unavailable, buffering sample: %s", exc)
            else:
                self.on_commit(self.storage.saved_batch, self.storage.events)
                return
        path = self.directory / f"{time.time_ns():020d}-{uuid4().hex}.json"
        data = {"batch": asdict(batch), "commands": self.storage.commands,
                "ids": list(self.storage.channel_ids.items())}
        try:
            self.directory.mkdir(exist_ok=True)
            temporary = path.with_suffix(".tmp")
            with temporary.open("x", encoding="utf8") as stream:
                json.dump(data, stream)
                stream.flush()
                os.fsync(stream.fileno())
            temporary.replace(path)
            data = None
        except OSError:
            self.logger.exception("Spool unavailable. Keeping sample in memory")
        self.queue.append((path, data))

    def flush(self, limit=50):
        for _ in range(min(limit, len(self.queue))):
            path, memory = self.queue[0]
            try:
                data = memory or json.loads(path.read_text(encoding="utf8"))
                record = data["batch"]
                readings = tuple(Measurement(**dict(item, quality=Quality(item["quality"])))
                                 for item in record["readings"])
                ids = {tuple(key): value for key, value in data["ids"]}
                result = self.storage.write(SampleBatch(record["timestamp"], readings),
                                            replay=(path.stem, ids, data["commands"]))
                if result is not None:
                    self.on_commit(self.storage.saved_batch, self.storage.events)
                if memory is None:
                    path.unlink(missing_ok=True)
                self.queue.popleft()
                self.last_error = None
            except (sqlite3.Error, OSError, ValueError, KeyError, TypeError) as exc:
                if str(exc) != self.last_error:
                    self.logger.error("Retry pending for %s: %s", path.name, exc)
                    self.last_error = str(exc)
                break
        return not self.queue
