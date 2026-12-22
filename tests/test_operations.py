from contextlib import closing
from dataclasses import replace
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent

from SpecLog.acquisition.measurement import Measurement, Quality, SampleBatch
from SpecLog.alarms.manager import AlarmHistory
from SpecLog.alarms.rules import AlarmState
from SpecLog.api import MonitoringAPI
from SpecLog.device.drivers.f70 import F70Driver
from SpecLog.logger.core import SpecLog
from SpecLog.logger.service import reload_logger
from SpecLog.logger.runner import supervise
from SpecLog.alarms.notifications import Notifications
from SpecLog.monitor import QApplication, MainWindow
from SpecLog.monitor.runner import MonitorSession
from SpecLog.monitor.demo import demo_config


class RuleTests(unittest.TestCase):
    def test_delay_hysteresis_rate_and_communication(self):
        rule = {"max": 10, "warning_high": 9, "alarm_delay": 2, "hysteresis": .5}
        state = AlarmState()
        reading = Measurement("a", "t", 11, Quality.OK)
        self.assertFalse(state.evaluate(reading, rule, 1000))
        self.assertTrue(state.evaluate(reading, rule, 3000))
        self.assertEqual(state.reason, "high")
        self.assertFalse(state.evaluate(replace(reading, value=9.6), rule, 4000))
        self.assertTrue(state.evaluate(replace(reading, value=9.3), rule, 5000))
        self.assertEqual(state.level, 1)
        state.evaluate(replace(reading, value=8.4), rule, 6000)
        self.assertEqual(state.level, 0)
        state.evaluate(reading, {"rate_limit": 1}, 7000)
        self.assertEqual(state.reason, "rate")
        state.evaluate(replace(reading, value=None, quality=Quality.TIMEOUT), {}, 8000)
        self.assertEqual(state.reason, "timeout")

    def test_driver_framing(self):
        driver = F70Driver()
        self.assertEqual(driver.command("$TE1"), "$TE140B8")
        self.assertEqual(driver.command("$ID1"), "$ID1D629")
        self.assertEqual(driver.command("$STA3504"), "$STA3504")
        with self.assertRaises(ValueError):
            driver.response("$TE1", "$TE1,12,0000\r")


class OperationsTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = Path(demo_config(self.root, "fault"))
        debug = patch("SpecLog.logger.core.debugLog")
        debug.start()
        self.addCleanup(debug.stop)

    def start(self):
        log = SpecLog(str(self.path))
        self.addCleanup(log.close)
        return log

    def test_alarm_lifecycle_and_acknowledgment_survive_restart(self):
        log = self.start()
        batch = log.log()
        self.assertEqual(len(batch.readings), 10)
        history = AlarmHistory(log.storage.path)
        event, = history.recent(active=True)
        self.assertEqual(event["reason"], "bits")
        self.assertTrue(history.acknowledge(event["id"]))
        self.assertFalse(history.acknowledge(event["id"]))
        log.close()
        log = self.start()
        log.log()
        self.assertEqual(len(history.recent()), 1)
        self.assertIsNotNone(history.recent()[0]["acknowledged_at"])
        self.path.write_text(self.path.read_text().replace("simulation = fault", "simulation = normal"))
        updated = reload_logger(log)
        self.addCleanup(updated.close)
        updated.log()
        self.assertEqual(history.recent(active=True), [])
        self.assertEqual(history.recent()[0]["kind"], "recovered")
        self.path.write_text("[SETTINGS]\nlog_interval = 0")
        self.assertIs(reload_logger(updated), updated)
        self.assertFalse(updated.closed)

    def test_failed_write_and_restart_replay_exactly_once(self):
        log = self.start()
        with patch.object(log.storage, "write", side_effect=sqlite3.OperationalError("busy")):
            log.log()
            path, = log.buffer.directory.glob("*.json")
            data = path.read_bytes()
            log.close()
        restarted = self.start()
        self.assertFalse(path.exists())
        self.assertEqual(restarted.storage.db.execute("SELECT count(*) FROM measurements").fetchone()[0], 10)
        restarted.close()
        # A crash between commit and file cleanup can leave an already applied record.
        path.write_bytes(data)
        again = self.start()
        self.assertFalse(path.exists())
        self.assertEqual(again.storage.db.execute("SELECT count(*) FROM batches").fetchone()[0], 1)

    def test_verified_backup_before_retention_and_low_space(self):
        log = self.start()
        batch = log.acquisition.acquire()
        log.storage.write(SampleBatch(batch.timestamp - 86400000 * 5, batch.readings))
        log.storage.write(batch)
        service = log.maintenance
        service.settings.update(backup_copies=2, retention_days=2, disk_warning_mb=1)
        with patch("SpecLog.storage.maintenance.shutil.disk_usage", return_value=Mock(free=0)):
            service.check()
            self.assertTrue(service.low_space)
            self.assertEqual(log.storage.db.execute("SELECT COUNT(*) FROM batches").fetchone()[0], 2)
        service.check()
        backup, = (log.storage.path.parent / "backups").glob("*.sqlite")
        with closing(sqlite3.connect(backup)) as db:
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM batches").fetchone()[0], 2)
        self.assertEqual(log.storage.db.execute("SELECT COUNT(*) FROM batches").fetchone()[0], 1)
        self.assertEqual(log.storage.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_api_auth_and_read_only(self):
        log = self.start()
        log.log()
        api = MonitoringAPI(log.storage.path, "x" * 32)
        env = {"REQUEST_METHOD": "GET", "PATH_INFO": "/v1/latest"}
        response = Mock()
        api(env, response)
        self.assertEqual(response.call_args.args[0], "401 Unauthorized")
        env["HTTP_AUTHORIZATION"] = "Bearer " + "x" * 32
        for route, length in (("latest", 10), ("history", 10), ("alarms", 1), ("health", 1)):
            env["PATH_INFO"] = "/v1/" + route
            self.assertEqual(len(json.loads(api(env, response)[0])), length)
            self.assertEqual(response.call_args.args[0], "200 OK")
        env["REQUEST_METHOD"] = "POST"
        api(env, response)
        self.assertEqual(response.call_args.args[0], "405 Method Not Allowed")

    def test_watchdog_restarts_crash_and_exits_cleanly(self):
        crashed, normal = Mock(exitcode=1), Mock(exitcode=0)
        for process in (crashed, normal):
            process.is_alive.return_value = False
        stop = Mock()
        stop.is_set.return_value = stop.wait.return_value = False
        with patch("SpecLog.logger.runner.multiprocessing.get_context") as context:
            context.return_value.Process.side_effect = [crashed, normal]
            supervise(self.path, stop, Mock())
        crashed.start.assert_called_once()
        normal.start.assert_called_once()
        self.assertFalse((self.root / "logger.running").exists())

    def test_notification_delivery_mock_only(self):
        with (
            patch.dict("os.environ", {"SPECLOG_SMTP_HOST": "mail.invalid",
                                     "SPECLOG_SMTP_FROM": "sender@example.invalid",
                                     "SPECLOG_SMTP_TO": "operator@example.invalid",
                                     "SPECLOG_SMTP_USER": ""}),
            patch("SpecLog.alarms.notifications.smtplib.SMTP_SSL") as smtp,
        ):
            log = self.start()
            log.log()
            log.close()
            smtp.assert_not_called()
            mail = Notifications(Mock())
            mail.publish(["demo event"])
            mail.close()
            smtp.return_value.__enter__.return_value.send_message.assert_called_once()

    def test_monitor_reload_and_alarm_dialog(self):
        app = QApplication.instance() or QApplication([])
        log = self.start()
        log.log()
        with patch("SpecLog.monitor.window.debugLog"):
            window = MainWindow(str(self.path))
            session = MonitorSession(window)
            overall = window.systemStatus
            logger = window.indicator_dictionary["Logger"]
            for indicator in (overall, logger):
                indicator.ensurePolished()
            self.assertEqual(overall.font().pointSize(), logger.font().pointSize())
            self.assertEqual(overall.sizeHint().height(), logger.sizeHint().height())
            window.summary.open_history()
            dialog = window.summary.dialog
            dialog.table.setCurrentCell(0, 0)
            dialog.acknowledge()
            self.assertIsNotNone(dialog.selected()["acknowledged_at"])
            self.path.write_text(self.path.read_text().replace("log_interval = 1", "log_interval = 15"))
            session.reload()
            self.assertEqual(session.window.log_interval, 15)
            self.assertEqual(session.window.readout_labels["2nd stage"].text()[-1], "K")
            session.watch.stop()
            session.window.close()
            session.window.deleteLater()
            # Dispose both windows on the GUI thread before worker tests start.
            app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
            app.processEvents()
