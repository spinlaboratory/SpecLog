import os
import re
import time as _time
import numpy as _np
from ...acquisition.validator import MeasurementProcessor
from ...logger.status import has_recent_log_activity, is_logger_running


class StatusController:
    def setStatus(self):
        """
        Set indicator values of devices
        """
        now = _time.monotonic()
        if now - self._last_process_check >= 2.0:
            self._logger_running = (
                self._is_logger_running() or self._has_recent_log_activity()
            )
            self._last_process_check = now

        logger_status_change = self._logger_running != (
            self.indicator_dictionary["Logger"].styleSheet()
            == self.logger_status[True]
        )
        if logger_status_change:
            self.indicator_dictionary["Logger"].setStyleSheet(
                self.logger_status[self._logger_running]
            )

        for device in self.device_config:
            if not self.device_config[device]["device_status"]:
                neutral = self.status[False].replace("red", "#899aa5")
                self.indicator_dictionary[device].setStyleSheet(neutral)
                for name in self.status_names[device]:
                    for indicator in self.commands[device][name]["indicators"]:
                        self.indicator_dictionary[device, name, indicator].setStyleSheet(neutral)
                continue
            if self._logger_running:
                readings = [
                    self.latest_data.get(self.getAlias(name), _np.nan)
                    for name in self.commands[device]
                ] if self.latest_data else []
                connected = bool(
                    self.device_config[device]["device_status"]
                    and readings
                    and any(not self._is_missing(value) for value in readings)
                )
                change_detected = connected != (
                    self.indicator_dictionary[device].styleSheet()
                    == self.status[True]
                )
                if change_detected:
                    self.indicator_dictionary[device].setStyleSheet(
                        self.status[connected]
                    )

                if self.latest_data:
                    for name in self.status_names[device]:
                        indicators = self.commands[device][name]['indicators']
                        indicators_reverse = self.commands[device][name]['indicators_reverse']
                        status = self.convertStringtoBit(
                            self.latest_data.get(self.getAlias(name), _np.nan),
                            len(indicators),
                            True,
                        )
                        if status == -1:
                            for i, indicator in enumerate(indicators):
                               self.indicator_dictionary[device, name, indicator].setStyleSheet(self.status[False])
                        else:
                            for i, indicator in enumerate(indicators):
                                bit = status[i] == "1"
                                res = bit if not indicators_reverse[i] else not bit
                                self.indicator_dictionary[device, name, indicator].setStyleSheet(self.status[res])
            else:
                self.indicator_dictionary[device].setStyleSheet(self.status[False])
                for name in self.status_names[device]:
                    indicators = self.commands[device][name]['indicators']
                    for indicator in indicators:
                        self.indicator_dictionary[device, name, indicator].setStyleSheet(self.status[False])

        self.setSystemStatus()

    def setSystemStatus(self):
        """
        Set System Status based on indicator values
        """
        indicator_error = any(
            "red" in indicator.styleSheet()
            for indicator in self.indicator_dictionary.values()
        )
        levels = self.warning_level_by_name.values()
        if indicator_error or 2 in levels:
            color = "red"
        elif 1 in levels:
            color = "orange"
        else:
            color = "green"

        stylesheet = re.sub(
            r"background-color\s*:\s*(?:red|green|orange)",
            f"background-color:{color}",
            self.systemStatus.styleSheet(),
        )
        self.systemStatus.setStyleSheet(stylesheet)
        return color == "green"

    def setWarningLevelByName(self):
        """
        Set warning level for system indicator
        """

        self.warning_level_by_name = {name: 0 for name in self.data_by_name}

    def printWarning(self):
        """
        Print warning if the value is not in range
        """
        for name in self.all_data_by_name:
            if name not in ["Date", "Time", "Seconds"]:
                warning_level = 0
                command_info = self.command_info_by_name.get(name, [None] * 4)
                minimum = command_info[0]
                maximum = command_info[1]
                static = command_info[2]
                value = self.all_data_by_name[name][-1]
                quality = None
                if getattr(self, "database_active", False):
                    quality, warning_level = self.sample_status.get(name, (None, 0))
                elif self._is_missing(value):
                    warning_level = 2
                elif command_info[3]:
                    expected = command_info[3]
                    if self.convertStringtoBit(value, len(expected), True) != expected:
                        warning_level = 2
                else:
                    warning_level = MeasurementProcessor.warning_level(
                        value, {"min": minimum, "max": maximum, "static": static}
                    )

                if (
                    warning_level > 0
                    and warning_level != self.warning_level_by_name[name]
                ):
                    current_time = (
                        self.all_data_by_name["Date"][-1]
                        + " "
                        + self.all_data_by_name["Time"][-1]
                    )
                    self.warning_level_by_name[name] = warning_level
                    if self._is_missing(value):
                        string = current_time + ": " + name + " has no valid data"
                        if quality:
                            string += f" ({quality})"
                    elif warning_level == 1:
                        string = current_time + ": " + name + " is reaching limit"
                    elif command_info[3]:
                        string = current_time + ": " + name + " differs from expected status"
                    elif warning_level == 2:
                        string = current_time + ": " + name + " exceeds limit"
                    self.warningText.appendPlainText(string)

                elif (
                    warning_level == 0 and self.warning_level_by_name[name] > 0
                ):  # warning ends
                    current_time = (
                        self.all_data_by_name["Date"][-1]
                        + " "
                        + self.all_data_by_name["Time"][-1]
                    )
                    self.warning_level_by_name[name] = warning_level
                    string = current_time + ": " + name + " warning/error clean."
                    self.warningText.appendPlainText(string)

    def clearWarning(self):
        """
        Clear warning information
        """
        for name in self.data_by_name:
            if name not in ["Date", "Time", "Seconds"]:
                self.warning_level_by_name[name] = 0
        self.warningText.clear()

        return True

    def convertStringtoBit(self, string, bits = None, reverse = False):
        '''
        convert string to bit string, and optionally to trim it and reverse it
        eg. if string is 301, the function will return 1100000001,
            if bits is 9 and reverse is False, the function will return 100000001,
            if reverse is True and bits is None, the function will return 1000000011,

            Trimming will be applied before Reverse.

        '''
        if self._is_missing(string):
            return -1

        value = str(string).strip()
        try:
            number = int(value, 16)
        except (TypeError, ValueError):
            return -1
        out = bin(number)
        out = out.replace('0b', '')
        if bits:
            out = out[-1 * bits:]
            if len(out) < bits:
                out = '0' * (bits - len(out)) + out
        if reverse:
            out = out[::-1]

        return out

    @staticmethod
    def _is_missing(value):
        try:
            return bool(_np.isnan(value))
        except (TypeError, ValueError):
            return value is None or value == "nan"

    @staticmethod
    def _is_logger_running() -> bool:
        return is_logger_running()

    def _has_recent_log_activity(self) -> bool:
        """Recognize active loggers that predate or do not use our mutex."""
        if getattr(self, "database_active", False):
            return self.reader.has_recent_sample(self.log_interval)
        if not self.current_file:
            return False
        path = os.path.join(self.file_dir, self.current_file)
        return has_recent_log_activity(path, self.log_interval)
