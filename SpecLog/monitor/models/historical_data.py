from pathlib import Path
import re
from datetime import datetime
import numpy as _np


class HistoricalData:
    def __init__(self, monitor):
        self.reader = monitor.reader
        self.file_dir = monitor.file_dir
        self.history_cache = monitor.history_cache
        self.command_info_by_name = monitor.command_info_by_name
        self.alias_by_name = monitor.alias_by_name
        self.bit_channels = monitor.bit_channels

    def history_rows(self, start, end, max_points):
        directory = Path(self.file_dir)
        primary = self.reader if self.reader.path.exists() else None
        paths = sorted(directory.glob("log_*.csv"))
        exported = primary.exports() if primary else set()
        legacy = [path for path in paths if path.name not in exported
                  and re.fullmatch(r"log_\d{8}(?:_\d+)?\.csv", path.name)]
        self.history_cache.prune(legacy)
        selected = []
        for path in legacy:
            try:
                day = datetime.strptime(path.name[4:12], "%Y%m%d")
            except ValueError:
                continue
            first = int((day - datetime(1970, 1, 1)).total_seconds())
            if start is not None and first + 86400 <= start:
                continue
            if end is not None and first > end:
                continue
            selected.append(path)
        self.history_cache.sync(selected)
        return self.history_cache.iter_rows(start, end, max_points, primary)

    def _history_rows_to_data(self, rows):
        data = {"Date": [], "Time": [], "Seconds": []}
        for name in self.command_info_by_name:
            data[name] = []

        for timestamp, date_text, time_text, payload in rows:
            data["Date"].append(date_text)
            data["Time"].append(time_text)
            data["Seconds"].append(timestamp)
            aliased = {
                self.alias_by_name.get(name, name): value
                for name, value in payload.items()
                if name not in {"Date", "Time"}
            }
            for name in aliased:
                if name not in data:
                    data[name] = [_np.nan] * (len(data["Date"]) - 1)
            for name in data:
                if name in {"Date", "Time", "Seconds"}:
                    continue
                value = aliased.get(name, "nan")
                if value == "nan":
                    data[name].append(_np.nan)
                elif name in self.bit_channels:
                    data[name].append(str(value))
                else:
                    try:
                        data[name].append(float(value))
                    except (TypeError, ValueError):
                        data[name].append(_np.nan)
        return data
