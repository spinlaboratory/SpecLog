"""Persistent acquisition and alarm summary for the monitor."""

import sqlite3
import shutil

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QLabel, QPushButton, QToolBar

from ...alarms.manager import AlarmHistory
from ..views.alarms import AlarmWindow


class SummaryBar(QToolBar):
    def __init__(self, window):
        super().__init__("Acquisition", window)
        self.window = window
        self.setMovable(False)
        self.setObjectName("summary")
        self.history = AlarmHistory(window.reader.path)
        self.dialog = AlarmWindow(self.history, window)
        self.source = QLabel()
        self.addWidget(self.source)
        self.addSeparator()
        self.last = QLabel()
        self.addWidget(self.last)
        self.space = QLabel()
        self.addWidget(self.space)
        self.button = QPushButton("Alarms")
        self.button.clicked.connect(self.open_history)
        self.addWidget(self.button)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(2000)
        self.refresh()

    def open_history(self):
        self.dialog.show()
        self.dialog.raise_()

    def refresh(self):
        w = self.window
        source = "SQLite" if w.database_active else "CSV"
        if any(d["protocol"].lower() == "simulated" for d in w.device_config.values()):
            source += "   /   SIMULATION"
        self.source.setText(f"{source}    ·    {w.log_interval} s")
        data = w.latest_data or {}
        self.last.setText("Latest sample    " + data.get("Time", "—"))
        try:
            free = shutil.disk_usage(w.file_dir).free
            low = free < w.settings["disk_warning_mb"] * 1024**2
            self.space.setText(("Low disk   " if low else "") + f"{free / 1024**3:.1f} GiB free")
            self.space.setStyleSheet("color:#ffbc86" if low else "")
            events = self.history.recent(active=True, limit=-1)
            pending = sum(not e["acknowledged_at"] for e in events)
            self.button.setText(f"Alarms    {len(events)} active    ·    {pending} new")
            self.button.setStyleSheet("background:#a43426;color:white" if pending else "")
        except (OSError, sqlite3.Error):
            self.button.setText("Alarm history unavailable")


STYLE = """
QMainWindow, QDialog {background:#f1f5f8; color:#17344a;}
QToolBar#summary {background:#15364d; border:none; padding:7px; spacing:14px;}
QToolBar#summary QLabel {color:white; font-weight:600; padding:0 6px;}
QGroupBox {background:white; border:1px solid #cad8df; border-radius:6px;
           margin-top:9px; padding-top:8px; font-weight:600; color:#183c52;}
QGroupBox::title {subcontrol-origin:margin; left:12px; padding:0 5px;}
QPushButton {background:#096c72; color:white; border:0; border-radius:4px;
             padding:5px 10px; font-weight:600;}
QPushButton:hover {background:#07555b;}
QPushButton:disabled {background:#dce4e8; color:#496171;}
QListWidget, QTableWidget, QPlainTextEdit {background:white; color:#183c52;
             border:1px solid #d9e1e6; alternate-background-color:#eef6f7;}
QListWidget::item {padding:3px;}
"""
