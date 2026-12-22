"""Daily CSV mirrors with header, ownership and size checks."""

import csv
from datetime import datetime
import io
import json


def csv_line(fields):
    stream = io.StringIO()
    csv.writer(stream, lineterminator="\r\n").writerow(fields)
    return stream.getvalue().encode("utf-8")


class CsvExporter:
    def __init__(self, storage, labels, max_kb):
        self.storage = storage
        self.labels = labels
        self.maximum = max_kb * 1024
        self.header = csv_line(["Date", "Time", *labels.values()])
        self.layout = json.dumps(list(labels.items()))
        self.path = None
        self.day = None

    def _select(self, day, size):
        directory = self.storage.path.parent
        db = self.storage.db
        base = f"log_{day}"
        # Never append to an untracked CSV. It may contain pre-migration data.
        existing = sorted(directory.glob(base + "*.csv"))
        if existing:
            last = existing[-1]
            record = db.execute(
                "SELECT layout FROM exports WHERE filename=?", (last.name,)
            ).fetchone()
            if record == (self.layout,) and self._fits(last, size):
                return last
        index = len(existing)
        while True:
            suffix = f"_{index:06d}" if index else ""
            path = directory / f"{base}{suffix}.csv"
            if not path.exists():
                break
            index += 1
        with db:
            db.execute("INSERT OR REPLACE INTO exports VALUES(?,?)",
                       (path.name, self.layout))
        with path.open("xb") as stream:
            stream.write(self.header)
        return path

    def _fits(self, path, size):
        if not path.is_file():
            return False
        length = path.stat().st_size
        if length < len(self.header):
            return False
        if self.maximum > 0 and length > len(self.header) and length + size > self.maximum:
            return False
        with path.open("rb") as stream:
            if stream.readline() != self.header:
                return False
            stream.seek(-1, 2)
            return stream.read(1) == b"\n"

    def write(self, batch):
        moment = datetime.fromtimestamp(batch.timestamp / 1000)
        day = moment.strftime("%Y%m%d")
        values = {(m.device, m.name): m.text for m in batch.readings}
        row = csv_line([moment.date(), moment.strftime("%H:%M:%S"),
                        *(values[key] for key in self.labels)])
        if day != self.day or not self._fits(self.path, len(row)):
            self.path = self._select(day, len(row))
            self.day = day
        with self.path.open("ab") as stream:
            stream.write(row)
        return self.path
