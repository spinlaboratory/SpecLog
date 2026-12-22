import os
import csv
import sqlite3
from ...storage.sqlite import DATABASE


class LiveController:
    def getFiles(self):
        """
        Get files from directory
        """
        self.all_file_list = sorted(
            file
            for file in os.listdir(self.file_dir)
            if file.startswith("log_") and file.endswith(".csv")
        )
        self.file_list = self.all_file_list[-self.number_of_files :]
        return True

    def updateFiles(self):
        """
        update files from directory
        """
        if self.database_active:
            return False
        files = sorted(
            file
            for file in os.listdir(self.file_dir)
            if file.startswith("log_") and file.endswith(".csv")
        )
        if files == self.all_file_list and not self.reader.path.exists():
            return False

        self.all_file_list = files
        self.file_list = files[-self.number_of_files :]
        self.getData()
        self._register_curves()
        return True

    def _register_curves(self):
        self.getPenByName()
        for name in self.all_names:
            if name not in self.line_by_name:
                self.line_by_name[name] = self.graphWidget.plot(
                    [], [], name=name, pen=self.pen_by_name[name]
                )
            if name not in self.warning_level_by_name:
                self.warning_level_by_name[name] = 0
            if (
                name not in self.hidden_list
                and name not in self.shown_list
                and name not in self.ignore_list
            ):
                if name in self.bit_channels:
                    self.ignore_list.append(name)
                else:
                    self.hidden_list.append(name)
                    self._populate_monitor_items()
        return True

    def _database_rows(self, initial=False):
        try:
            if initial:
                # Limit startup work to the configured live window.
                limit = self._live_limit()
                rows = list(self.reader.rows(limit=limit))
            else:
                rows = list(self.reader.rows(after=self.last_batch, limit=1000))
            if rows:
                self.sample_status = {
                    self.alias_by_name.get(key, key): status
                    for key, status in self.reader.status(rows[-1][0]).items()
                }
        except sqlite3.Error:
            self.debugLogger.exception("Cannot read primary log yet")
            return False

        self.database_active = True
        self.current_file = DATABASE
        if self.f is not None:
            self.f.close()
            self.f = None
        for bid, _, date, clock, payload in rows:
            names = self.convertNames(["Date", "Time", *payload])
            self.updateDataToDict(names, [date, clock, *payload.values()], self.all_data_by_name)
            self.last_batch = bid
        if not rows and not initial:
            return False
        data = self.all_data_by_name
        excess = len(data["Seconds"]) - self._live_limit()
        if excess > 0:
            for column in data.values():
                del column[:excess]
        self.all_x = data["Seconds"]
        names = [n for n in data if n not in {"Date", "Time", "Seconds"}]
        changed = initial or names != self.all_names
        self.all_names = names
        if initial:
            self.window_length = self.windowLength.value()
            self.x = self.all_x[-self.window_length:]
            self.data_by_name = {n: data[n][-self.window_length:] for n in names}
        elif changed:
            self._register_curves()
        return bool(rows)

    def _live_limit(self):
        hours = self.limit_hours if self.limit_hours > 0 else self.number_of_files * 24
        return max(self.windowLength.value(), hours * 3600 // self.log_interval, 1)

    def getData(self):
        """
        Get data from logger files when monitor starts. It is not used for updating data reading
        """
        self.all_data_by_name = {"Date": [], "Time": [], "Seconds": []}
        self.latest_data = None
        window_length = self.windowLength.value()

        if self.reader.path.exists():
            self._database_rows(initial=True)
            if self.database_active:
                return True

        if not self.file_list:
            if self.f is not None:
                self.f.close()
            self.f = None
            self.current_file = None
            self.names = []
            self.all_names = []
            self.all_x = self.all_data_by_name["Seconds"]
            self.data_by_name = {}
            self.x = []
            self.window_length = window_length
            self.debugLogger.warning("Logged data not found; waiting for logger")
            return True

        if self.f is not None:
            self.f.close()
            self.f = None

        # When the monitor starts or a new file presents
        for file in self.file_list:
            f = open(os.path.join(self.file_dir, file), "r", newline="")
            names = next(csv.reader(f), [])
            if names and names[0]:
                names = self.convertNames(
                    names
                )  # at this point, the name is used locally
                for data in csv.reader(f, delimiter=","):
                    self.all_data_by_name = self.updateDataToDict(
                        names, data, self.all_data_by_name, self.limit_hours
                    )

            if file != self.file_list[-1]:  # close the file
                f.close()
            else:  # leave the current file open for further reading
                # after reading all data, put the local names list to global
                self.current_file = file
                self.f = f
                self.names = names
                self.window_length = window_length

            # for initial data dictionary
            self.all_names = [
                name
                for name in self.all_data_by_name.keys()
                if name not in ["Date", "Time", "Seconds"]
            ]  # get list of data name except Date, Time and Seconds
            self.all_x = self.all_data_by_name["Seconds"]
            self.data_by_name = {
                name: val[-1 * window_length :]
                for name, val in self.all_data_by_name.items()
                if name not in ["Date", "Time", "Seconds"]
            }
            self.x = self.all_x[-1 * window_length :]

    def updateData(self):
        """
        Update data when new line appears or new file presents

        This is the data checking processing and used for live data
        """

        if getattr(self, "database_active", False):
            changed = self._database_rows()
            if self.plot_type:
                self.livePlot()
            else:
                self.staticPlot()
            return changed

        if not self.file_list or self.f is None:
            return False

        if self.current_file != self.file_list[-1]:
            self.f.close()  # when new file exist, close the previous file
            self.current_file = self.file_list[-1]
            self.f = open(os.path.join(self.file_dir, self.current_file), "r", newline="")
            self.names = next(csv.reader(self.f), [])
            self.names = self.convertNames(self.names)  # convert names list from alias

        self.line = self.f.readline().strip("\n")
        if self.line:
            self.all_data_by_name = self.updateDataToDict(
                self.names, next(csv.reader([self.line])), self.all_data_by_name, self.limit_hours
            )
            # self.all_x doesn't need to be updated because it is the reference to self.all_data_by_name['Seconds']

        if self.plot_type:
            self.livePlot()

        else:
            self.staticPlot()
