"""Coordinate scheduled acquisition, durable storage and optional export."""

from datetime import datetime
from pathlib import Path
import sqlite3

from ..alarms.notifications import Notifications
from ..storage.maintenance import Maintenance
from ..storage.recovery import RetryBuffer
from ..acquisition.manager import AcquisitionManager
from ..acquisition.measurement import channel_labels
from ..acquisition.scheduler import FixedRateScheduler
from ..acquisition.validator import MeasurementProcessor
from ..config.settings import loggerConfig
from ..device import DeviceManager
from ..storage.csv import CsvExporter
from ..storage.sqlite import DATABASE, SQLiteStorage
from .debug import debugLog


class SpecLog:
    def __init__(self, config_file: str = None, protocols=None, *, parsed=None):
        self.config = parsed or loggerConfig(config_file)
        self.debugLogger = debugLog(config_file, parsed=self.config).logger
        self.settings = self.config.settings
        self.commands = self.config.commands
        self.device_config = self.config.devices
        self.protocols = protocols
        self.delay = int(self.settings["log_interval"])
        self.scheduler = FixedRateScheduler(self.delay, self.debugLogger)
        self.max_size = int(self.settings["save_file_size_kb"])
        self.log_dir = self.settings["log_folder_location"] + "/LOG/"
        directory = Path(self.log_dir)
        directory.mkdir(parents=True, exist_ok=True)
        self.labels = channel_labels(self.commands)
        self.current_log_file = None
        self.warning = 0
        self.data_by_variable = {}
        self.storage = SQLiteStorage(directory / DATABASE, self.config)
        self.exporter = None
        self.closed = False
        simulated = any(d["protocol"].lower() == "simulated" for d in self.device_config.values())
        self.notifications = Notifications(self.debugLogger, enabled=not simulated)
        self.maintenance = Maintenance(self.storage.path, self.settings, self.debugLogger)
        self.buffer = RetryBuffer(self.storage, self.debugLogger, self._committed)
        try:
            if self.settings["csv_export"]:
                self.exporter = CsvExporter(self.storage, self.labels, self.max_size)
            self.connectDevices()
            self.buffer.flush()
        except Exception:
            self.close()
            raise

    def log(self):
        """Collect at most one due sample. The database commits before export."""
        if not self.scheduler.due():
            return None
        batch = self.acquisition.acquire()
        self.buffer.flush()
        self.buffer.submit(batch)
        self.maintenance.tick()
        return self.storage.saved_batch if not self.buffer.queue else batch

    def _committed(self, batch, events):
        self.notifications.publish(events)
        self.warning = max((m.warning for m in batch.readings), default=0)
        moment = datetime.fromtimestamp(batch.timestamp / 1000)
        self.data_by_variable = {
            "Date": str(moment.date()), "Time": moment.strftime("%H:%M:%S"),
            **{self.labels.get((m.device, m.name), f"{m.device}.{m.name}"): m.text for m in batch.readings},
        }
        if self.exporter and list(self.labels) == [(m.device, m.name) for m in batch.readings]:
            try:
                self.current_log_file = str(self.exporter.write(batch))
            except (OSError, sqlite3.Error):
                self.debugLogger.exception("CSV export failed for saved batch %s", batch.timestamp)

    def connectDevices(self):
        if hasattr(self, "acquisition"):
            self.acquisition.close()
        self.devices = DeviceManager(self.config, self.debugLogger, protocols=self.protocols)
        self.available_addresses = self.devices.deviceAddresses
        self.acquisition = AcquisitionManager(self.devices, self.commands, self.debugLogger)
        return True

    def reconnectDevices(self):
        return self.devices.reconnectDevices()

    def close(self):
        if self.closed:
            return
        self.closed = True
        try:
            if hasattr(self, "acquisition"):
                self.acquisition.close()
            if not self.buffer.flush(limit=len(self.buffer.queue)):
                self.debugLogger.warning("%d samples still pending at shutdown", len(self.buffer.queue))
        finally:
            self.maintenance.close()
            self.notifications.close()
            self.storage.close()

    def _returnStringConverter(self, string, delimiter, index):
        """Compatibility adapter for callers of the original parser."""
        try:
            return MeasurementProcessor.field(string, delimiter, index)
        except (AttributeError, IndexError, TypeError):
            self.debugLogger.error("Cannot parse response %r", string)
            return "nan"
