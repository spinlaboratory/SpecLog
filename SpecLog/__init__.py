"""Public SpecLog API."""

import sys

from .config import editor, loggerConfig, settings
from .device import DEVICE, Device, DeviceManager, DeviceProtocol, EthernetProtocol, SerialProtocol
from .logger import SpecLog, core, debug, debugLog, startup, status
from .logger import runner as run_logger
from .monitor import (
    HistoricalDataWindow, HistoryCache, MainWindow, MonitorDateAxisItem,
    TimeOnlyAxisItem, history, set_historical_plot_title, style,
)
from .monitor import runner as run_monitor
from .ui import plotting
from .version import __version__

# Preserve imports from the original flat layout, including installed launchers.
for _name, _module in {
    "SpecLog": core,
    "debugLog": debug,
    "loggerConfig": settings,
    "config_editor": editor,
    "logger_status": status,
    "startup_task": startup,
    "history": history,
    "monitor_style": style,
    "run_logger": run_logger,
    "run_monitor": run_monitor,
}.items():
    sys.modules[f"{__name__}.{_name}"] = _module
    globals().setdefault(_name, _module)

__all__ = [
    "SpecLog", "loggerConfig", "debugLog", "DEVICE", "Device", "DeviceManager",
    "DeviceProtocol", "EthernetProtocol", "SerialProtocol", "MainWindow", "HistoricalDataWindow",
    "HistoryCache", "MonitorDateAxisItem", "TimeOnlyAxisItem",
    "set_historical_plot_title", "plotting", "__version__",
]
