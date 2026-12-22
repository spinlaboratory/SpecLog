"""Wire monitor models and controllers to the Qt window."""

import os
from pathlib import Path
from PySide6.QtWidgets import QMainWindow, QPushButton, QSizePolicy
from PySide6 import QtCore
from ..acquisition.measurement import channel_labels
from ..storage.sqlite import DATABASE, SQLiteReader
from ..config.settings import loggerConfig
from ..logger.debug import debugLog
from ..ui.plotting import Ui_MainWindow
from .models.history import HistoryCache
from .style import load_monitor_style
from .models.historical_data import HistoricalData
from .controllers.live import LiveController
from .controllers.history import HistoryController
from .controllers.plot import PlotController
from .controllers.status import StatusController
from .models.live_data import LiveData
from .views.dashboard import Dashboard
from .widgets.summary import SummaryBar, STYLE


class MainWindow(
    QMainWindow, Ui_MainWindow, LiveController, HistoryController,
    PlotController, StatusController, LiveData, Dashboard,
):
    historyLoaded = QtCore.Signal(object)
    historyFailed = QtCore.Signal(str)

    def __init__(self, config_file: str = None, number_of_files: int = 10):
        super().__init__()
        self.setupUi(self)
        self.setStyleSheet(STYLE)
        self.groupBox_4.setTitle("Monitor Messages")
        self.groupBox_6.setTitle("Device Status")
        self.groupBox_3.setTitle("System Status")
        self.systemStatus.setText("Overall")
        self._configure_monitor_items_ui()
        self.groupBox_4.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.groupBox_3.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed
        )
        self.gridLayout_2.setColumnStretch(1, 1)
        self.gridLayout_2.setColumnStretch(2, 1)
        self.groupBox.hide()
        self.groupBox_5.setTitle("Plot Controls")
        self.groupBox_5.setMinimumHeight(84)
        self.groupBox_5.setMaximumHeight(84)
        self.historicalDataButton = QPushButton(
            "Historical Data", self.groupBox_5
        )
        self.gridLayout_4.addWidget(self.historicalDataButton, 1, 0, 1, 2)
        self.historical_data_window = None

        # configuration file
        config = loggerConfig(config_file)
        self.config_file = config.config_file
        self.settings = config.settings
        self.limit_hours = int(self.settings['limit_hours'])
        self.log_interval = max(1, int(self.settings["log_interval"]))
        self.device_config = config.devices
        self.file_dir = self.settings["log_folder_location"] + "/LOG/"
        labels = channel_labels(config.commands)
        aliases = channel_labels(config.commands, aliases=True)
        self.commands = {
            device: {
                labels[device, name]: dict(info, alias=aliases[device, name])
                for name, info in channels.items()
            }
            for device, channels in config.commands.items()
        }
        self.bit_channels = {aliases[d, n] for d, channels in config.commands.items()
                             for n, info in channels.items() if info["bits"] or info["indicators"]}
        self.units = {aliases[d, n]: info.get("unit") or ""
                      for d, channels in config.commands.items() for n, info in channels.items()}
        self.reader = SQLiteReader(Path(self.file_dir) / DATABASE, labels)
        self.database_active = False
        self.last_batch = 0
        self.sample_status = {}
        self.monitor_style = load_monitor_style()
        self._main_curve_style_slot = {}
        self._main_curve_pen = {}
        self.number_of_files = max(1, number_of_files)
        os.makedirs(self.file_dir, exist_ok=True)
        self.current_file = None
        self.f = None
        self.names = []
        self.latest_data = None
        self._logger_running = False
        self._last_process_check = 0.0
        self._history_loading = False
        self.history_cache = HistoryCache(
            os.path.join(self.file_dir, "monitor_cache.sqlite")
        )
        self.historyLoaded.connect(self._history_loaded)
        self.historyFailed.connect(self._history_failed)
        self.getAlias()
        self.getCommandInfoByName()
        self.history_model = HistoricalData(self)
        self.history_rows = self.history_model.history_rows
        self._history_rows_to_data = self.history_model._history_rows_to_data
        self.status_string = ""

        # debug log
        self.debugLogger = debugLog(config_file).logger

        # get files from directionary
        self.getFiles()
        self.getData()
        self.setWarningLevelByName()
        self.getPenByName()
        self.getLine()  # initialize plot

        # Shown items
        if not self.loadDisplaySettings():
            self.saveDisplaySettings()  # initial saving

        self._populate_monitor_items()

        # Status Indicator
        self.setLEDIndicator()
        self.setStatus()

        # Buttons and Menu settings
        self.shownListWidget.itemChanged.connect(self._monitor_item_changed)
        self.clearWarningText.clicked.connect(
            self.clearWarning
        )  # button to clear warning message
        self.setPlotType()

        self.timer = QtCore.QTimer()
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.updateFiles)
        self.timer.timeout.connect(self.updateData)
        self.timer.timeout.connect(self.refresh_readouts)
        self.timer.timeout.connect(self.setStatus)
        self.timer.timeout.connect(self.printWarning)
        self.timer.timeout.connect(self.plot)
        self.summary = SummaryBar(self)
        self.addToolBar(self.summary)
        self.timer.start()

    def closeEvent(self, event):
        self.timer.stop()
        self.summary.timer.stop()
        if self.f is not None:
            self.f.close()
            self.f = None
        super().closeEvent(event)
