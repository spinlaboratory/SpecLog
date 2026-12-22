import csv
from datetime import datetime
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch

from SpecLog.acquisition.measurement import SampleBatch
from SpecLog.logger import SpecLog
from SpecLog.monitor.history import HistoryCache
from SpecLog.monitor import MainWindow, HistoricalDataWindow, QApplication
from SpecLog.storage.sqlite import SQLiteReader


class Transport:
    def __init__(self):
        self.calls = []
        self.responses = {"A": "ERR\n", "B": "32.1\n"}
        self.barrier = None

    def refresh(self):
        pass

    def available_addresses(self):
        return list(self.responses)

    def is_available(self, address):
        return address in self.responses

    def connect(self, settings):
        return settings["address"]

    def query(self, address, command, termination):
        self.calls.append((address, command))
        if command == "*IDN?":
            return "INSTRUMENT\n"
        if self.barrier:
            self.barrier.wait(3)
        return self.responses[address]

    def close(self, connection):
        pass


class StorageTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.transport = Transport()
        self.config = self.root / "test.cfg"
        self.template = f"""[SETTINGS]
log_folder_location = {self.root}
log_interval = 10
limit_hours = 48
save_file_size_kb = 1
csv_export = True

[A]
device_status = True
address = A
temperature = READ?, min = 5, alias = Temperature, unit = K

[B]
device_status = True
address = B
temperature = READ?, max = 30, alias = Temperature, unit = K
"""
        self.config.write_text(self.template)
        debug = patch("SpecLog.logger.core.debugLog")
        debug.start()
        self.addCleanup(debug.stop)

    def start(self):
        log = SpecLog(str(self.config), protocols={"serial": self.transport})
        self.addCleanup(log.close)
        return log

    def test_concurrent_channels_commit_once_and_recover_from_bad_data(self):
        self.transport.barrier = threading.Barrier(2)
        log = self.start()
        self.transport.calls.clear()
        batch = log.log()
        self.assertEqual(len(self.transport.calls), 2)
        self.assertIsNone(log.log())
        reader = SQLiteReader(log.storage.path, log.labels)
        self.assertEqual(reader.count(None, None), 1)
        result = log.storage.db.execute("""
            SELECT d.name,c.name,c.unit,m.value,m.quality,m.warning,m.timestamp
            FROM measurements m JOIN channels c ON m.channel_id=c.id
            JOIN devices d ON c.device_id=d.id ORDER BY d.name
        """).fetchall()
        self.assertEqual(result, [
            ("A", "temperature", "K", None, "invalid_response", 2, batch.timestamp),
            ("B", "temperature", "K", 32.1, "ok", 2, batch.timestamp),
        ])
        self.transport.responses["A"] = "15\n"
        log.scheduler.deadline = None
        log.log()
        self.assertEqual(len(self.transport.calls), 4)
        self.assertEqual(list(reader.rows(after=1))[0][-1],
                         {"A.temperature": "15", "B.temperature": "32.1"})
        with open(log.current_log_file, newline="") as f:
            rows = list(csv.reader(f))
        self.assertEqual(rows[0], ["Date", "Time", "A.temperature", "B.temperature"])
        self.assertEqual(rows[1][2:], ["nan", "32.1"])
        self.assertEqual(len(rows), 3)

    def test_failed_batch_rolls_back_and_csv_failure_does_not(self):
        log = self.start()
        batch = log.acquisition.acquire()
        with self.assertRaises(sqlite3.IntegrityError):
            log.storage.write(SampleBatch(batch.timestamp, (batch.readings[0],) * 2))
        self.assertEqual(log.storage.db.execute("SELECT count(*) FROM batches").fetchone()[0], 0)
        with patch.object(log.exporter, "write", side_effect=PermissionError):
            log.log()
        self.assertEqual(log.storage.db.execute("SELECT count(*) FROM measurements").fetchone()[0], 2)

    def test_csv_disabled_timeout_and_disabled_device(self):
        self.config.write_text(self.template.replace("csv_export = True", "csv_export = False")
                               .replace("[B]\ndevice_status = True", "[B]\ndevice_status = False"))
        self.transport.responses["A"] = ""
        log = self.start()
        batch = log.log()
        self.assertEqual([r.quality.value for r in batch.readings], ["timeout", "disabled"])
        self.assertFalse(list(log.storage.path.parent.glob("*.csv")))
        self.assertEqual(log.devices.devices["A"].info.state, "retry_wait")

    def test_rotation_by_size_day_and_changed_config_preserves_original(self):
        log = self.start()
        batch = log.log()
        original = Path(log.current_log_file)
        for _ in range(50):
            log.exporter.write(batch)
        self.assertNotEqual(log.exporter.path, original)
        self.assertLessEqual(original.stat().st_size, 1024)
        next_day = SampleBatch(batch.timestamp + 86400000, batch.readings)
        other = log.exporter.write(next_day)
        self.assertNotEqual(other.name[4:12], original.name[4:12])
        log.close()
        snapshots = {p: p.read_bytes() for p in original.parent.glob("*.csv")}
        self.config.write_text(self.template.replace("temperature =", "pressure ="))
        restarted = self.start()
        restarted.log()
        self.assertNotIn(Path(restarted.current_log_file), snapshots)
        for path, content in snapshots.items():
            self.assertEqual(path.read_bytes(), content)

    def test_legacy_append_partial_line_and_history_merge(self):
        log = self.start()
        legacy = log.storage.path.parent / datetime.now().strftime("log_%Y%m%d.csv")
        header = b"Date, Time, old\n"
        legacy.write_bytes(header + b"2020-01-01, 00:00:00, 10\n")
        log.log()
        reader = SQLiteReader(log.storage.path, log.labels)
        self.assertNotIn(legacy.name, reader.exports())
        self.assertIn(Path(log.current_log_file).name, reader.exports())
        cache = HistoryCache(self.root / "cache.sqlite")
        cache.sync([legacy])
        self.assertEqual(len(cache.query(primary=reader)), 2)
        with legacy.open("ab") as f:
            f.write(b"2020-01-01, 00:00:01, 2")
        cache.sync([legacy])
        self.assertEqual(len(cache.query()), 1)
        with legacy.open("ab") as f:
            f.write(b"0\n")
        cache.sync([legacy])
        self.assertEqual([r[-1]["old"] for r in cache.query()], ["10", "20"])
        legacy.write_bytes(header + b"2019-01-01, 00:00:00, 5\n")
        cache.sync([legacy])
        self.assertEqual(len(cache.query()), 1)

    def test_live_and_historical_monitor_read_primary_without_double_counting(self):
        app = QApplication.instance() or QApplication([])
        log = self.start()
        self.transport.responses["A"] = "15\n"
        batch = log.log()
        for offset in range(1, 6):
            log.storage.write(SampleBatch(batch.timestamp + offset * 1000, batch.readings))
        with patch("SpecLog.monitor.window.debugLog"):
            monitor = MainWindow(str(self.config))
        self.addCleanup(monitor.close)
        self.assertTrue(monitor.database_active)
        self.assertEqual(monitor.latest_data["A.Temperature"], 15)
        self.assertEqual(monitor.latest_data["B.Temperature"], 32.1)
        self.assertEqual(monitor.sample_status["B.Temperature"], ("ok", 2))
        self.assertFalse(monitor.updateData())
        log.storage.write(SampleBatch(batch.timestamp + 6000, batch.readings))
        self.assertTrue(monitor.updateData())
        self.assertEqual(len(monitor.all_x), 7)
        self.assertTrue(monitor._has_recent_log_activity())
        legacy = self.root / "LOG" / "log_20200101.csv"
        legacy.write_text("Date, Time, A.temperature\n2020-01-01, 00:00:00, 7\n")
        self.assertEqual(len(list(monitor.history_rows(None, None, None))), 8)
        start, end = monitor.all_x[0], monitor.all_x[-1]
        display = monitor._history_rows_to_data(monitor.history_rows(start, end, 2))
        self.assertEqual(len(display["Seconds"]), 2)
        history = HistoricalDataWindow(monitor)
        self.addCleanup(history.close)
        history._history_loaded((history._request_id, display))
        output = self.root / "selected.csv"
        with (
            patch.object(history, "selected_plot_items", return_value=["A.Temperature"]),
            patch("SpecLog.monitor.historical.QFileDialog.getSaveFileName",
                  return_value=(str(output), "")),
        ):
            history.save_data()
        with output.open(newline="") as stream:
            self.assertEqual(len(list(csv.reader(stream))), 8)
        self.assertIsNotNone(app)
