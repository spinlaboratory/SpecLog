import inspect
import io
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from SpecLog import monitor as monitor_module
from SpecLog.monitor.history import HistoryCache


class MonitorLogicTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt_app = (
            monitor_module.QApplication.instance()
            or monitor_module.QApplication(["monitor-tests"])
        )

    def test_file_discovery_is_sorted_filtered_and_honors_count(self):
        monitor = SimpleNamespace(file_dir="unused", number_of_files=2)
        with patch.object(
            monitor_module.os,
            "listdir",
            return_value=[
                "display_settings.txt",
                "log_20260103.csv",
                "quick_plot_log_old.py",
                "log_20260101.csv",
                "log_20260102.csv",
            ],
        ):
            self.assertTrue(monitor_module.MainWindow.getFiles(monitor))

        self.assertEqual(
            monitor.file_list, ["log_20260102.csv", "log_20260103.csv"]
        )

    def test_bit_conversion_rejects_invalid_data_without_eval(self):
        monitor = SimpleNamespace(_is_missing=monitor_module.MainWindow._is_missing)
        self.assertEqual(
            monitor_module.MainWindow.convertStringtoBit(
                monitor, "12C", bits=9, reverse=True
            ),
            "001101001",
        )
        self.assertEqual(
            monitor_module.MainWindow.convertStringtoBit(
                monitor, "not-a-number", bits=9
            ),
            -1,
        )

    def test_warning_escalates_from_near_limit_to_error(self):
        warning_text = Mock()
        monitor = SimpleNamespace(
            all_data_by_name={
                "Date": ["2026-01-01"],
                "Time": ["00:00:00"],
                "temperature": [10.2],
            },
            command_info_by_name={
                "temperature": [10, 20, None, None]
            },
            warning_level_by_name={"temperature": 0},
            warningText=warning_text,
            _is_missing=monitor_module.MainWindow._is_missing,
        )

        monitor_module.MainWindow.printWarning(monitor)
        self.assertEqual(monitor.warning_level_by_name["temperature"], 1)
        monitor.all_data_by_name["temperature"][-1] = 9
        monitor_module.MainWindow.printWarning(monitor)
        self.assertEqual(monitor.warning_level_by_name["temperature"], 2)
        self.assertEqual(warning_text.appendPlainText.call_count, 2)

    def test_recent_log_activity_detects_pre_mutex_logger(self):
        monitor = SimpleNamespace(
            current_file="log_20260101.csv",
            file_dir="logs",
            log_interval=10,
        )
        with (
            patch.object(monitor_module.os.path, "getmtime", return_value=90),
            patch.object(monitor_module._time, "time", return_value=100),
        ):
            self.assertTrue(
                monitor_module.MainWindow._has_recent_log_activity(monitor)
            )

        with (
            patch.object(monitor_module.os.path, "getmtime", return_value=50),
            patch.object(monitor_module._time, "time", return_value=100),
        ):
            self.assertFalse(
                monitor_module.MainWindow._has_recent_log_activity(monitor)
            )

    def test_eof_poll_preserves_latest_device_reading(self):
        latest = {"temperature": 42.0}
        monitor = SimpleNamespace(
            current_file="log_20260101.csv",
            file_list=["log_20260101.csv"],
            f=io.StringIO(""),
            latest_data=latest,
            plot_type=True,
            livePlot=Mock(),
            staticPlot=Mock(),
        )

        self.assertFalse(monitor_module.MainWindow.updateData(monitor))
        self.assertIs(monitor.latest_data, latest)
        monitor.livePlot.assert_called_once_with()

    def test_history_downsampling_preserves_bucket_extremes(self):
        rows = [
            (1, "2026-01-01", "00:00:01", {"value": "5"}),
            (2, "2026-01-01", "00:00:02", {"value": "-10"}),
            (3, "2026-01-01", "00:00:03", {"value": "100"}),
            (4, "2026-01-01", "00:00:04", {"value": "7"}),
        ]
        envelope = HistoryCache._bucket_envelope(rows)
        self.assertEqual(envelope[0][3]["value"], -10.0)
        self.assertEqual(envelope[1][3]["value"], 100.0)

    def test_adaptive_axis_time_labels_include_date(self):
        axis = monitor_module.MonitorDateAxisItem(utcOffset=0)
        labels = axis.tickStrings([0, 3661], scale=1, spacing=60)
        self.assertEqual(labels[0], "1970-01-01\n00:00")
        self.assertEqual(labels[1], "1970-01-01\n01:01")
        self.assertEqual(axis.style["hideOverlappingLabels"], 70)
        self.assertTrue(
            all("2026-08-05" in level.exampleText for level in axis.zoomLevels.values())
        )

    def test_narrow_axis_falls_back_to_center_tick(self):
        axis = monitor_module.MonitorDateAxisItem(utcOffset=0)
        with patch.object(
            monitor_module.pg.DateAxisItem,
            "tickValues",
            return_value=[],
        ):
            levels = axis.tickValues(100, 200, 100)
        self.assertEqual(levels, [(100, [150])])

    def test_monitor_reserves_space_for_two_line_tick_labels(self):
        source = inspect.getsource(monitor_module.MainWindow.getLine)
        self.assertIn('QFont("Arial", 10)', source)
        self.assertIn("tickTextHeight=42", source)
        self.assertIn("setHeight(52)", source)

    def test_data_selection_uses_start_plus_duration_in_days(self):
        start = 1_700_000_000
        monitor = SimpleNamespace(
            startTime=SimpleNamespace(text=lambda: "202311142213"),
            durationValue=SimpleNamespace(value=lambda: 2.0),
            durationUnit=SimpleNamespace(currentText=lambda: "Days"),
            warningText=Mock(),
            returnSeconds=lambda value: start,
            _history_loading=True,
        )

        self.assertFalse(
            monitor_module.MainWindow.getSelectedDataRangeByDate(monitor)
        )
        self.assertEqual(
            monitor.static_time_range,
            [start, start + 2 * 24 * 60 * 60],
        )

    def test_duration_requires_start_unless_all_is_selected(self):
        monitor = SimpleNamespace(
            startTime=SimpleNamespace(text=lambda: "yyyymmddHHMM"),
            durationValue=SimpleNamespace(value=lambda: 1.0),
            durationUnit=SimpleNamespace(currentText=lambda: "Hours"),
            warningText=Mock(),
            returnSeconds=lambda value: None,
        )

        self.assertFalse(
            monitor_module.MainWindow.getSelectedDataRangeByDate(monitor)
        )
        monitor.warningText.appendPlainText.assert_called_once()

    def test_reset_clears_data_selection_controls(self):
        monitor = SimpleNamespace(
            plot_type=False,
            selected_data_by_file=True,
            selected_data_by_date=True,
            static_update_request=True,
            startTime=Mock(),
            durationValue=Mock(),
            durationUnit=Mock(),
            statusbar=Mock(),
        )

        monitor_module.MainWindow.setLive(monitor)

        monitor.startTime.clear.assert_called_once_with()
        monitor.durationValue.setValue.assert_called_once_with(0)
        monitor.durationUnit.setCurrentIndex.assert_called_once_with(0)
        self.assertTrue(monitor.plot_type)
