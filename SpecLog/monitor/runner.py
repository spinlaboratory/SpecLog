"""Qt application process for SpecMonitor."""

import os
import sys
import ctypes
import argparse
from contextlib import ExitStack
import tempfile
from PySide6.QtCore import QTimer, Qt
from ..logger.service import revision, validate_runtime
from ..config.settings import loggerConfig
from ..logger.core import SpecLog
from ..logger.debug import close_handlers
from .demo import demo_config, SCENARIOS
from PySide6.QtWidgets import QApplication

from .window import MainWindow

_monitor_mutex = None


def _another_monitor_is_running():
    """Use a Windows named mutex instead of repeatedly querying processes."""
    global _monitor_mutex
    if os.name != "nt":
        return False
    _monitor_mutex = ctypes.windll.kernel32.CreateMutexW(
        None, False, "Local\\SpecLog.SpecMonitor"
    )
    return ctypes.windll.kernel32.GetLastError() == 183


class MonitorSession:
    def __init__(self, window):
        self.window = window
        self.version = revision(window.config_file)
        self.watch = QTimer()
        self.watch.timeout.connect(self.reload)
        self.watch.start(1500)

    def reload(self):
        current = self.window
        version = revision(current.config_file)
        if not version or version == self.version:
            return
        self.version = version
        try:
            validate_runtime(loggerConfig(current.config_file))
            updated = MainWindow(current.config_file, current.number_of_files)
        except Exception:
            current.debugLogger.exception("Ignoring invalid monitor configuration")
            current.statusbar.showMessage("Configuration update failed. Check debug_log.txt.")
            return
        updated.restoreGeometry(current.saveGeometry())
        self.window = updated
        updated.show()
        if current.historical_data_window is not None:
            current.historical_data_window.close()
        current.summary.dialog.close()
        current.close()
        current.deleteLater()


def main_func(argv=None):
    parser = argparse.ArgumentParser(prog="SpecMonitor")
    parser.add_argument("number_of_file", type=int, nargs="?", default=10)
    parser.add_argument("--simulate", choices=SCENARIOS, nargs="?", const="normal")
    args = parser.parse_args(argv)
    if not args.simulate and _another_monitor_is_running():
        return

    app = QApplication([sys.argv[0]])
    with ExitStack() as resources:
        path = None
        if args.simulate:
            directory = resources.enter_context(tempfile.TemporaryDirectory())
            resources.callback(close_handlers)
            path = demo_config(directory, args.simulate)
            log = SpecLog(path)
            resources.callback(log.close)
            log.log()
            timer = QTimer()
            timer.timeout.connect(log.log)
            timer.start(100)
            resources.callback(timer.stop)
        session = MonitorSession(MainWindow(path, max(1, args.number_of_file)))
        if args.simulate:
            session.window.shownListWidget.item(0).setCheckState(Qt.CheckState.Checked)
        session.window.show()
        app.exec()
        session.watch.stop()


if __name__ == "__main__":
    main_func()
