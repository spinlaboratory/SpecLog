"""Operator view of current conditions and recorded alarm transitions."""

from datetime import datetime
import sqlite3

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QDialog, QHBoxLayout, QLabel, QPushButton,
    QTableWidget, QTableWidgetItem, QVBoxLayout,
)


class AlarmWindow(QDialog):
    def __init__(self, history, parent):
        super().__init__(parent)
        self.history = history
        self.setWindowTitle("SpecMonitor  •  Alarm history")
        self.resize(970, 470)
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        self.active = QCheckBox("Active only")
        self.active.toggled.connect(self.refresh)
        controls.addWidget(self.active)
        self.message = QLabel()
        controls.addWidget(self.message, 1)
        self.ack = QPushButton("Acknowledge selected")
        self.ack.clicked.connect(self.acknowledge)
        controls.addWidget(self.ack)
        layout.addLayout(controls)
        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(
            ["Time", "Device", "Channel", "Event", "Reason", "Value", "Status"]
        )
        self.table.setAlternatingRowColors(True)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.itemSelectionChanged.connect(self._selection)
        layout.addWidget(self.table)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()
        self.timer.start(3000)

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def selected(self):
        item = self.table.item(self.table.currentRow(), 0)
        return item.data(Qt.ItemDataRole.UserRole) if item else None

    def _selection(self):
        event = self.selected()
        self.ack.setEnabled(bool(event and event["active"] and not event["acknowledged_at"]))

    def acknowledge(self):
        event = self.selected()
        if event:
            try:
                self.history.acknowledge(event["id"])
                self.refresh()
            except sqlite3.Error as error:
                self.message.setText(str(error))

    def refresh(self):
        try:
            events = self.history.recent(active=self.active.isChecked())
        except sqlite3.Error as error:
            self.message.setText(str(error))
            return
        previous = self.selected()
        self.table.setCurrentCell(-1, -1)
        self.table.setRowCount(len(events))
        for row, event in enumerate(events):
            status = "Active" if event["active"] else "Closed"
            if event["acknowledged_at"]:
                status += " · acknowledged"
            fields = [datetime.fromtimestamp(event["timestamp"] / 1000).strftime("%Y-%m-%d %H:%M:%S"),
                      event["device"], event["channel"], event["kind"], event["reason"],
                      event["value"] if event["value"] is not None else "—", status]
            for column, value in enumerate(fields):
                item = QTableWidgetItem(str(value))
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, event)
                self.table.setItem(row, column, item)
            if previous and previous["id"] == event["id"]:
                self.table.setCurrentCell(row, 0)
        self.table.resizeColumnsToContents()
        self.message.setText(f"{len(events)} recent events")
        self._selection()
