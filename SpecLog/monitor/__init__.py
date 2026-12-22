"""Live and historical monitoring."""

import sys
from .models import history
from .views import historical_window as historical
from .widgets import time_axis as axes

# Keep existing import paths for clients of the earlier layout.
sys.modules[__name__ + ".axes"] = axes
sys.modules[__name__ + ".history"] = history
sys.modules[__name__ + ".historical"] = historical

from .widgets.time_axis import MonitorDateAxisItem, TimeOnlyAxisItem
from .views.historical_window import HistoricalDataWindow, set_historical_plot_title
from .models.history import HistoryCache
from .window import MainWindow

# Historically accessible from the single monitor module.
from PySide6.QtWidgets import QApplication
from .controllers.status import _time, os
from .controllers.plot import pg
from .style import load_monitor_style, make_curve_pens

__all__ = [
    "MainWindow", "HistoricalDataWindow", "HistoryCache",
    "MonitorDateAxisItem", "TimeOnlyAxisItem", "set_historical_plot_title",
]
