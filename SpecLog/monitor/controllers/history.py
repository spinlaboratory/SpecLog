import csv
import threading
from datetime import datetime
from PySide6.QtWidgets import QFileDialog
from ..views.historical_window import HistoricalDataWindow


class HistoryController:
    def setPlotType(self):
        """
        The setToStatic button will set the static plot
        The setToLive button will set the live plot
        By default, the plot is live
        """
        self.plot_type = True  # plot is live
        self.historicalDataButton.clicked.connect(self.openHistoricalData)
        # Historical files are loaded from the Historical Data window so the main
        # graph always remains a live plot.
        self.menuFile.menuAction().setVisible(False)

    def openHistoricalData(self):
        if self.historical_data_window is None:
            self.historical_data_window = HistoricalDataWindow(self)
        else:
            self.historical_data_window.refresh_items()
        self.historical_data_window.show()
        self.historical_data_window.raise_()
        self.historical_data_window.activateWindow()

    def setStatic(self):
        """
        Set plot type to static if the input is valid, or give the error and set plot type back to live
        """
        self.getSelectedDataRangeByDate()

    def setLive(self):
        self.plot_type = True
        self.selected_data_by_file = False
        self.selected_data_by_date = False
        self.static_update_request = False
        self.startTime.clear()
        self.durationValue.setValue(0)
        self.durationUnit.setCurrentIndex(0)
        self.statusbar.clearMessage()

    def loadStaticFile(self):
        """
        Load file from menu bar
        """
        filename, ext = QFileDialog.getOpenFileName(
            caption="Import File", dir=self.file_dir, filter="*.csv"
        )
        if filename and "log_" in filename and '.csv' in filename:  # if a file is selected and file is valid
            try:
                self.temp_data_by_name = {"Date": [], "Time": [], "Seconds": []}
                with open(filename, "r", newline="") as f:
                    names = next(csv.reader(f), [])
                    names = self.convertNames(names)
                    for data in csv.reader(f, delimiter=","):
                        self.temp_data_by_name = self.updateDataToDict(
                            names, data, self.temp_data_by_name
                        )
                if self.temp_data_by_name["Date"]:
                    self.plot_type = False
                    self.static_update_request = True
                    self.selected_data_by_file = True
                    self.selected_data_by_date = False

                    return True
                else:
                    self.warningText.appendPlainText("The selected file is empty.")

            except Exception:
                self.debugLogger.exception("Could not load static file %s", filename)
                self.warningText.appendPlainText(
                    "The selected file is invalid or compromised."
                )

        self.static_update_request = False
        self.selected_data_by_file = False
        return False

    def getSelectedDataRangeByDate(self):
        """
        Use formatted input dates to calculated the index range, and give the index for staticPlot function
        """
        self.time_is_valid = True  # initial True and force to False if input time is not valid. This value is used for making a new static plot

        # Get the start time and calculate the end from the selected duration.

        # Value explains
        # False: the incorrect format that will give the warning message, and the plot will not be static until the input is correct
        # None: the not given value, eg. [1, None] means 1 s to the moment when user click ok and plot is static
        # seconds (int): the seconds converted from formatted input. eg. [500, 1500] means 500 s to 1500 s

        # The format is yyyymmddHHMM, where yyyy is complete year, mm is complete month, dd is complete day, HH is hour in 24 hour format, and MM is minutes
        # Hours and minutes are optional, the rest are required
        # If the Input and string 'yyyymmddHHMM' or empty, it will assign None to list

        start = self.returnSeconds(self.startTime.text().strip())
        duration = self.durationValue.value()
        if start is False:
            self.warningText.appendPlainText("Static input time is not valid")
            self.time_is_valid = False
            return False
        if start is None and duration > 0:
            self.warningText.appendPlainText(
                "Start Time is required when Duration is not All."
            )
            self.time_is_valid = False
            return False

        multiplier = 24 * 60 * 60 if self.durationUnit.currentText() == "Days" else 60 * 60
        end = start + duration * multiplier if start is not None and duration > 0 else None
        self.static_time_range = [start, end]

        if self.time_is_valid:
            start, end = self.static_time_range
            if start is not None and end is not None and start > end:
                self.warningText.appendPlainText(
                    "Static input time is not valid: end time should be later than start time"
                )
                self.time_is_valid = False
                return False
            if self._history_loading:
                return False

            self._history_loading = True
            self.statusbar.showMessage("Loading historical data…")
            max_points = max(1000, self.graphWidget.width() * 2)
            self._history_thread = threading.Thread(
                target=self._load_history,
                args=(start, end, max_points),
                daemon=True,
            )
            self._history_thread.start()
            return True

        return False

    def _load_history(self, start, end, max_points):
        try:
            rows = self.history_rows(start, end, max_points)
            self.historyLoaded.emit(self._history_rows_to_data(rows))
        except Exception as error:
            self.debugLogger.exception("Historical data loading failed")
            self.historyFailed.emit(str(error))

    def _history_loaded(self, data):
        self._history_loading = False
        self.statusbar.clearMessage()
        if not data["Seconds"]:
            self.warningText.appendPlainText(
                "No logged data was found in the selected range."
            )
            return
        self.temp_data_by_name = data
        self.plot_type = False
        self.static_update_request = True
        self.selected_data_by_file = True
        self.selected_data_by_date = False

    def _history_failed(self, message):
        self._history_loading = False
        self.statusbar.clearMessage()
        self.warningText.appendPlainText(
            f"Historical data could not be loaded: {message}"
        )

    def returnSeconds(self, time: str):
        """
        Check if a time string is valid in format yyyymmdd or yyyymmddHH or yyyymmddHHMM or empty and return seconds
        """

        # check empty
        if time == "yyyymmddHHMM" or not time:  # by default or not given
            return None

        # check length:
        if len(time) not in [
            len("yyyymmdd"),
            len("yyyymmddHH"),
            len("yyyymmddHHMM"),
        ]:  # incorrect length
            return False

        if len(time) == len("yyyymmdd"):
            try:
                datetime_object = datetime.strptime(time, "%Y%m%d")
            except ValueError:
                return False

        elif len(time) == len("yyyymmddHH"):
            try:
                datetime_object = datetime.strptime(time, "%Y%m%d%H")
            except ValueError:
                return False

        elif len(time) == len("yyyymmddHHMM"):
            try:
                datetime_object = datetime.strptime(time, "%Y%m%d%H%M")
            except ValueError:
                return False
        else:
            return False

        delta = datetime_object - datetime(1970, 1, 1)  # use 1970/1/1 as reference

        return int(delta.total_seconds())

    def binary_search(self, array, value):
        """
        It is used for searching the index of closest value in a given array. The method is binary search, faster in large array

        Please be notified that the array has been sorted already. The return is modified to get the index

        Reference: https://www.geeksforgeeks.org/find-closest-number-array/
        """
        if value == None:
            return None

        n = len(array)
        if value < array[0]:
            return 0
        elif value > array[-1]:
            return n - 1

        i = 0  # lower limit
        j = n  # upper limit

        while i < j:
            mid = (i + j) // 2

            if array[mid] == value:
                return mid

            if value < array[mid]:  # in the case value is on the left side of array
                if (
                    mid > 0 and value > array[mid - 1]
                ):  # array[mid] > value > array[mid - 1]
                    return self.get_closest(mid - 1, mid, value, array)

                j = mid  # move upper limit to mid

            else:  # in the case value is on the right side of array
                if (
                    mid < n - 1 and value < array[mid + 1]
                ):  # array[mid] < value < array[mid + 1]
                    return self.get_closest(1, mid + 1, value, array)

                i = mid + 1  # move lower limit to mid

        return mid

    def get_closest(self, index1, index2, target, array):
        if target - array[index1] >= array[index2] - target:
            return index2
        else:
            return index1
