"""Qt editor for the public SpecLog configuration file."""

import ast
from configparser import ConfigParser
import locale
import os
from pathlib import Path
import shutil
import sys
import tempfile
from xml.etree import ElementTree

from PySide6.QtCore import QProcess, QTimer
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QInputDialog,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QTableWidgetItem,
)

from ..alarms.rules import OPTIONS
from ..device.drivers import DRIVERS, F70Driver
from ..storage.sqlite import DATABASE, SQLiteReader
from .config import ensure_public_config
from .settings import communication_defaults, loggerConfig
from ..logger.status import has_recent_log_activity, is_logger_running
from ..logger.startup import (
    POWERSHELL,
    TASK_SCHEDULER,
    control_arguments,
    query_arguments,
    state_arguments,
)
from ..ui.config_editor import IndicatorEditor, setup_config_editor_ui
from ..ui.measurements import MeasurementProfile


class ConfigEditor(QMainWindow):
    def __init__(self, config_path=None):
        super().__init__()
        self.config_path = Path(config_path or ensure_public_config())
        self.config = ConfigParser(interpolation=None)
        self.current_section = None
        self.logger_action = None
        self.logger_action_uses_task = False
        self.logger_log_offset = 0
        self.startup_state = "Checking..."
        self.scheduled_task_running = False
        self._closing = False
        self.setWindowTitle("SpecLog Configuration")
        self.resize(900, 600)
        self._build_ui()
        self.load_config()

    def _build_ui(self):
        setup_config_editor_ui(self)
        self.full_logger_message = ""
        self.logger_message_is_error = False
        self._setup_processes()

    def _setup_processes(self):
        self.logger_process = QProcess(self)
        self.logger_process.setProcessChannelMode(
            QProcess.ProcessChannelMode.MergedChannels
        )
        self.logger_process.finished.connect(self._logger_command_finished)
        self.logger_process.errorOccurred.connect(self._logger_command_error)
        self.task_state_process = QProcess(self)
        self.task_state_process.setProcessChannelMode(
            QProcess.ProcessChannelMode.MergedChannels
        )
        self.task_state_process.finished.connect(self._task_state_finished)
        self.task_state_process.errorOccurred.connect(
            lambda error: self._set_activity_status_or_unavailable()
        )
        self.logger_timer = QTimer(self)
        self.logger_timer.setInterval(1000)
        self.logger_timer.timeout.connect(self._refresh_logger_status)
        self.logger_timer.start()
        self._refresh_logger_status()

        self.startup_process = QProcess(self)
        self.startup_process.setProcessChannelMode(
            QProcess.ProcessChannelMode.MergedChannels
        )
        self.startup_process.finished.connect(self._startup_command_finished)
        self.startup_process.errorOccurred.connect(self._startup_command_error)
        self.startup_query_process = QProcess(self)
        self.startup_query_process.setProcessChannelMode(
            QProcess.ProcessChannelMode.MergedChannels
        )
        self.startup_query_process.finished.connect(self._startup_query_finished)
        self.startup_query_process.errorOccurred.connect(self._startup_query_error)
        self.startup_timer = QTimer(self)
        self.startup_timer.setInterval(5000)
        self.startup_timer.timeout.connect(self._refresh_startup_status)
        self.startup_timer.start()
        self._refresh_startup_status()

    def closeEvent(self, event):
        """Stop status probes before Qt destroys the editor's widgets."""
        self._closing = True
        for timer_name in ("logger_timer", "startup_timer"):
            timer = getattr(self, timer_name, None)
            if timer is not None:
                timer.stop()

        # A process can emit errorOccurred while its parent and sibling widgets
        # are being torn down.  Block those callbacks first, then ensure no
        # child process is left running when its QProcess wrapper is destroyed.
        for process_name in (
            "task_state_process",
            "startup_query_process",
            "logger_process",
            "startup_process",
        ):
            process = getattr(self, process_name, None)
            if process is None:
                continue
            process.blockSignals(True)
            if process.state() == QProcess.ProcessState.NotRunning:
                continue
            process.terminate()
            if not process.waitForFinished(500):
                process.kill()
                process.waitForFinished(1000)

        super().closeEvent(event)

    def _update_command_buttons(self, tab_index):
        self.add_value_command_button.setVisible(tab_index == 0)
        self.add_status_command_button.setVisible(tab_index == 1)

    def _set_logger_message(self, message, popup=False):
        message = str(message).strip()
        self.full_logger_message = message
        self.logger_message_is_error = popup
        self.logger_message_area.setPlainText(message)
        self.logger_message_area.setStyleSheet(
            "QPlainTextEdit { color: #b00020; }" if popup else ""
        )
        scrollbar = self.logger_message_area.verticalScrollBar()
        scrollbar.setValue(scrollbar.maximum())

    @staticmethod
    def _is_logger_running():
        return is_logger_running()

    def _refresh_logger_status(self):
        if self._closing:
            return
        if os.name != "nt":
            self.logger_status_label.setText("Status unavailable")
            self.start_logger_button.setEnabled(False)
            self.stop_logger_button.setEnabled(False)
            return
        # "Unknown" means that the task was found but its XML did not expose a
        # startup setting we understand.  Its runtime state is still available
        # from Task Scheduler and is more authoritative than the process-local
        # mutex check (the task normally runs as SYSTEM).
        if self.startup_state in {"Enabled", "Disabled", "Unknown"}:
            if (
                self.task_state_process.state()
                != QProcess.ProcessState.NotRunning
            ):
                return
            self.task_state_process.start(
                POWERSHELL,
                state_arguments(),
            )
            return
        running = self._is_logger_running()
        if not running and self.startup_state == "Unavailable":
            self._set_activity_status_or_unavailable()
            return
        self._set_logger_running_state(running)

    def _task_state_finished(self, exit_code, exit_status):
        output = self._decode_process_output(self.task_state_process.readAll()).strip()
        if exit_status != QProcess.ExitStatus.NormalExit or exit_code:
            self.scheduled_task_running = False
            self._set_activity_status_or_unavailable()
            return
        try:
            state = int(output)
        except ValueError:
            self.scheduled_task_running = False
            self._set_activity_status_or_unavailable()
            return
        # MSFT_TaskState: Disabled=1, Queued=2, Ready=3, Running=4.
        self.scheduled_task_running = state in {2, 4}
        self._set_logger_running_state(self.scheduled_task_running)

    def _set_logger_running_state(self, running, controllable=True, label=None):
        if running is None:
            self.logger_status_label.setText("Status unavailable")
            self.logger_status_label.setStyleSheet(
                "color: gray; font-weight: bold;"
            )
            self.start_logger_button.setEnabled(False)
            self.stop_logger_button.setEnabled(False)
            return
        self.logger_status_label.setText(
            label or ("Running" if running else "Stopped")
        )
        self.logger_status_label.setStyleSheet(
            "color: green; font-weight: bold;"
            if running
            else "color: red; font-weight: bold;"
        )
        command_active = (
            self.logger_process.state() != QProcess.ProcessState.NotRunning
        )
        self.start_logger_button.setEnabled(
            controllable and not running and not command_active
        )
        self.stop_logger_button.setEnabled(
            controllable and running and not command_active
        )

    def _set_activity_status_or_unavailable(self):
        if self._has_recent_log_activity():
            self._set_logger_running_state(
                True, controllable=False, label="Running (log activity)"
            )
        else:
            self._set_logger_running_state(None)

    def _has_recent_log_activity(self):
        try:
            settings = self.config["SETTINGS"]
            log_dir = Path(settings["log_folder_location"]) / "LOG"
            log_interval = settings["log_interval"]
            if (log_dir / DATABASE).exists():
                return SQLiteReader(log_dir / DATABASE, {}).has_recent_sample(log_interval)
            latest = max(
                log_dir.glob("log_*.csv"),
                key=lambda path: path.stat().st_mtime,
            )
        except (KeyError, OSError, ValueError):
            return False
        return has_recent_log_activity(latest, log_interval)

    def _run_logger_command(self, action):
        if self.logger_process.state() != QProcess.ProcessState.NotRunning:
            return
        self.logger_action = action
        self.logger_action_uses_task = True
        debug_log = self._debug_log_path()
        try:
            self.logger_log_offset = debug_log.stat().st_size
        except OSError:
            self.logger_log_offset = 0
        self._set_logger_message(
            "Starting SpecLogger..." if action == "start" else "Stopping SpecLogger..."
        )
        self.start_logger_button.setEnabled(False)
        self.stop_logger_button.setEnabled(False)
        self.logger_process.start(
            sys.executable, ["-m", "SpecLog.SpecLogger", action]
        )

    def _logger_command_finished(self, exit_code, exit_status):
        output = bytes(self.logger_process.readAll()).decode(errors="replace").strip()
        action = self.logger_action
        used_task = self.logger_action_uses_task
        self.logger_action = None
        self.logger_action_uses_task = False
        if exit_status != QProcess.ExitStatus.NormalExit or exit_code:
            self._set_logger_message(
                output or f"SpecLogger command failed with exit code {exit_code}.",
                popup=True,
            )
            self._refresh_logger_status()
            return
        if output:
            self._set_logger_message(output)
        if used_task:
            self._set_logger_message(
                "SpecLogger scheduled task start requested."
                if action == "start"
                else "SpecLogger scheduled task stopped."
            )
            QTimer.singleShot(800, self._refresh_logger_status)
            return
        QTimer.singleShot(1200, lambda: self._verify_logger_action(action))

    def _logger_command_error(self, error):
        self._set_logger_message(
            f"Could not run the SpecLogger command: "
            f"{self.logger_process.errorString()}",
            popup=True,
        )
        self.logger_action = None
        self._refresh_logger_status()

    def _verify_logger_action(self, action):
        self._refresh_logger_status()
        running = self._is_logger_running()
        succeeded = running if action == "start" else not running
        if succeeded:
            self._set_logger_message(
                "SpecLogger started." if running else "SpecLogger stopped."
            )
        else:
            error = self._latest_logger_error()
            self._set_logger_message(
                error
                or (
                    "SpecLogger stopped before startup completed."
                    if action == "start"
                    else "SpecLogger did not stop."
                ),
                popup=True,
            )

    def _refresh_startup_status(self):
        if self._closing:
            return
        if os.name != "nt":
            self._set_startup_state("Unavailable")
            return
        if (
            self.startup_process.state() != QProcess.ProcessState.NotRunning
            or self.startup_query_process.state()
            != QProcess.ProcessState.NotRunning
        ):
            return
        # Keep the last known state while this background query runs. Changing
        # Unavailable to Checking here makes the logger-status timer briefly
        # bypass its log-activity fallback and flash "Stopped".
        self.startup_query_process.start(
            TASK_SCHEDULER,
            query_arguments(xml=True),
        )

    def _startup_query_finished(self, exit_code, exit_status):
        raw_output = bytes(self.startup_query_process.readAll())
        output = self._decode_process_output(raw_output)
        if exit_status != QProcess.ExitStatus.NormalExit:
            self._set_startup_state("Unavailable")
            self._set_logger_message(
                output or "Could not query the SpecLogger startup task.",
                popup=True,
            )
            return
        if exit_code:
            lowered = output.lower()
            missing = any(
                phrase in lowered
                for phrase in (
                    "cannot find",
                    "does not exist",
                    "path specified",
                )
            )
            self._set_startup_state("Not installed" if missing else "Unavailable")
            if not missing:
                self._set_logger_message(
                    output
                    or "The startup task exists but this account cannot query it. "
                    "Run the configuration editor as administrator.",
                    popup=True,
                )
            return
        try:
            enabled = self._parse_task_enabled(raw_output)
        except (ElementTree.ParseError, StopIteration, ValueError):
            self._set_startup_state("Unknown")
            self._set_logger_message(
                "Task Scheduler returned an unreadable startup-task definition.",
                popup=True,
            )
            return
        self._set_startup_state("Enabled" if enabled else "Disabled")

    def _startup_query_error(self, error):
        self._set_startup_state("Unavailable")
        self._set_logger_message(
            f"Could not query the startup task: "
            f"{self.startup_query_process.errorString()}",
            popup=True,
        )

    @staticmethod
    def _parse_task_enabled(raw_output):
        """Read the Enabled setting from UTF-8 or UTF-16 task XML."""
        raw = bytes(raw_output)
        try:
            root = ElementTree.fromstring(raw)
        except ElementTree.ParseError:
            text = ConfigEditor._decode_process_output(raw)
            declaration_end = text.find("?>")
            if declaration_end >= 0:
                text = text[declaration_end + 2 :]
            root = ElementTree.fromstring(text.lstrip("\ufeff\r\n "))
        enabled_element = next(
            (
                element
                for element in root.iter()
                if element.tag.rsplit("}", 1)[-1] == "Enabled"
            ),
            None,
        )
        # Enabled is optional in the Task Scheduler schema and defaults to
        # true when omitted.
        if enabled_element is None:
            return True
        enabled_text = enabled_element.text
        normalized = (enabled_text or "").strip().lower()
        if normalized not in {"true", "false"}:
            raise ValueError(f"Unexpected Enabled value: {enabled_text!r}")
        return normalized == "true"

    def _set_startup_state(self, state):
        previous_state = self.startup_state
        self.startup_state = state
        self.startup_status_label.setText(state)
        color = {
            "Enabled": "green",
            "Disabled": "red",
            "Not installed": "red",
        }.get(state, "gray")
        self.startup_status_label.setStyleSheet(
            f"color: {color}; font-weight: bold;"
        )
        command_active = (
            self.startup_process.state() != QProcess.ProcessState.NotRunning
        )
        self.enable_startup_button.setEnabled(
            not command_active and state in {"Disabled", "Not installed"}
        )
        self.disable_startup_button.setEnabled(
            not command_active and state == "Enabled"
        )
        if state != previous_state and state != "Checking...":
            self._refresh_logger_status()

    def _run_startup_command(self, enabled):
        if self.startup_process.state() != QProcess.ProcessState.NotRunning:
            return
        self._set_logger_message(
            "Enabling startup..." if enabled else "Disabling startup..."
        )
        self.enable_startup_button.setEnabled(False)
        self.disable_startup_button.setEnabled(False)
        self.startup_process.start(
            sys.executable,
            ["-m", "SpecLog.SpecLogger", "-startup", str(enabled)],
        )

    def _startup_command_finished(self, exit_code, exit_status):
        output = self._decode_process_output(self.startup_process.readAll()).strip()
        if exit_status != QProcess.ExitStatus.NormalExit or exit_code:
            self._set_logger_message(
                output
                or "Could not change startup. Run the configuration editor as "
                "administrator.",
                popup=True,
            )
        else:
            self._set_logger_message(
                output.splitlines()[-1] if output else "Startup setting updated."
            )
        QTimer.singleShot(500, self._refresh_startup_status)

    def _startup_command_error(self, error):
        self._set_logger_message(
            f"Could not change startup: {self.startup_process.errorString()}",
            popup=True,
        )
        self._refresh_startup_status()

    @staticmethod
    def _decode_process_output(output):
        raw = bytes(output)
        if raw.startswith((b"\xff\xfe", b"\xfe\xff")) or b"\x00" in raw[:100]:
            return raw.decode("utf-16", errors="replace")
        return raw.decode(locale.getpreferredencoding(False), errors="replace")

    def _latest_logger_error(self):
        debug_log = self._debug_log_path()
        try:
            with debug_log.open("rb") as stream:
                stream.seek(self.logger_log_offset)
                text = stream.read().decode("utf-8", errors="replace")
            lines = text.splitlines()
        except OSError:
            return ""
        for line in reversed(lines):
            if " - ERROR - " in line or " - CRITICAL - " in line:
                return line
        return ""

    def _debug_log_path(self):
        try:
            folder = Path(self.config["SETTINGS"]["log_folder_location"])
        except KeyError:
            return Path("debug_log.txt")
        return folder / "LOG" / "debug_log.txt"

    def load_config(self):
        self.current_section = None
        self.config = ConfigParser(interpolation=None)
        read = self.config.read(self.config_path)
        if not read:
            QMessageBox.critical(
                self, "Configuration error", f"Could not read {self.config_path}"
            )
            return
        self.setWindowTitle(f"SpecLog Configuration - {self.config_path.name}")
        self.status_label.setToolTip(str(self.config_path))
        self.section_list.blockSignals(True)
        self.section_list.clear()
        self.section_list.addItems(self.config.sections())
        self.section_list.blockSignals(False)
        if self.section_list.count():
            self.section_list.setCurrentRow(0)
        self.status_label.setText("Loaded")

    def _commit_current_section(self):
        if not self.current_section:
            return
        values = {}
        for table in [self.table]:
            for row in range(table.rowCount()):
                key_item = table.item(row, 0)
                value_item = table.item(row, 1)
                key = key_item.text().strip() if key_item else ""
                value = value_item.text().strip() if value_item else ""
                if not key:
                    raise ValueError(
                        f"Section [{self.current_section}] has an empty key"
                    )
                normalized = key.lower()
                if normalized in values:
                    raise ValueError(
                        f"Section [{self.current_section}] contains duplicate key "
                        f"{key!r}"
                    )
                values[normalized] = value
        if self.current_section != "SETTINGS":
            command_tables = (
                (self.value_command_table, ["alias", "min", "max", "static", "unit", *OPTIONS]),
                (
                    self.bit_command_table,
                    ["alias", "alarm_delay"],
                ),
            )
            for table, option_names in command_tables:
                for row in range(table.rowCount()):
                    key = self._cell_text(table, row, 0)
                    selector = table.cellWidget(row, 1)
                    command = selector.currentData() if selector else self._cell_text(table, row, 1)
                    if not key or not command:
                        raise ValueError(
                            f"Section [{self.current_section}] has a measurement with "
                            "an empty variable or source"
                        )
                    normalized = key.lower()
                    if normalized in values:
                        raise ValueError(
                            f"Section [{self.current_section}] contains duplicate "
                            f"key {key!r}"
                        )
                    parts = [command]
                    for column, option in enumerate(option_names, start=2):
                        option_value = self._cell_text(table, row, column)
                        if option_value:
                            parts.append(f"{option} = {option_value}")
                    if table is self.bit_command_table:
                        indicators = self._indicator_data(table, row)
                        if not indicators:
                            raise ValueError(
                                f"Status measurement {key!r} requires at least one "
                                "indicator"
                            )
                        bits, bit_static = self._calculate_bit_settings(indicators)
                        indicator_values = [
                            ("*" if item["reverse"] else "") + item["name"]
                            for item in indicators
                        ]
                        defaults = self._measurement_defaults(
                            values.get("driver", "generic"), normalized, command
                        )
                        if indicator_values != defaults.get("indicators"):
                            parts.extend([
                                f"bits = {bits}",
                                f"bit_static = {bit_static}",
                                f"indicators = {indicator_values!r}",
                            ])
                    values[normalized] = ", ".join(parts)
        self.config.remove_section(self.current_section)
        self.config.add_section(self.current_section)
        for key, value in values.items():
            self.config.set(self.current_section, key, value)

    def change_section(self, section):
        try:
            self._commit_current_section()
        except ValueError as error:
            QMessageBox.warning(self, "Invalid value", str(error))
            return
        self.current_section = section or None
        self.section_label.setText(f"Values - [{section}]" if section else "Values")
        self.table.setRowCount(0)
        self.value_command_table.setRowCount(0)
        self.bit_command_table.setRowCount(0)
        if not section or not self.config.has_section(section):
            return
        is_settings = section == "SETTINGS"
        self.profile = MeasurementProfile(section, self.config[section].get("driver", ""))
        self.ethernet_button.setVisible(not is_settings)
        attributes = communication_defaults(self.config[section].get("protocol", "serial"))
        self.value_tabs.setTabText(0, "Settings" if is_settings else "Communication")
        self.table.setHorizontalHeaderLabels(
            ["Setting", "Value"] if is_settings else ["Attribute", "Value"]
        )
        self.value_tabs.setTabVisible(1, not is_settings)
        for key, value in self.config.items(section):
            if is_settings or key in attributes:
                self._append_row(self.table, key, value)
            else:
                self._append_command_row(key, value)
        if not is_settings:
            self.profile.configure(self)

    def _refresh_measurement_tab(self, index):
        """Apply a changed driver when leaving the communication editor."""
        if index != 1 or not self.current_section or self.current_section == "SETTINGS":
            return
        driver = next((self._cell_text(self.table, row, 1).lower()
                       for row in range(self.table.rowCount())
                       if self._cell_text(self.table, row, 0).lower() == "driver"), "")
        if driver != self.profile.driver:
            self.change_section(self.current_section)

    @staticmethod
    def _append_row(table, key, value):
        row = table.rowCount()
        table.insertRow(row)
        table.setItem(row, 0, QTableWidgetItem(key))
        table.setItem(row, 1, QTableWidgetItem(value))

    @staticmethod
    def _cell_text(table, row, column):
        item = table.item(row, column)
        return item.text().strip() if item else ""

    @staticmethod
    def _measurement_defaults(driver, variable, selector):
        """Show inherited options without expanding them in the saved file."""
        try:
            if driver.lower() == "f70" and selector.lower() == "disabled":
                selector = "enabled"
            return DRIVERS[driver.lower()].measurement(variable.lower(), selector) or {}
        except (KeyError, ValueError):
            # A partially edited selector is validated on save.
            return {}

    def _append_command_row(self, variable, command_string):
        parts = loggerConfig._split_command_items(command_string)
        command = parts[0].strip() if parts else ""
        options = {}
        for part in parts[1:]:
            if "=" in part:
                key, value = part.split("=", 1)
                options[key.strip().lower()] = value.strip()
        driver = self.config.get(self.current_section, "driver", fallback="generic")
        defaults = self._measurement_defaults(driver, variable, command)
        is_bit_status = "bits" in options or "bits" in defaults
        table = self.bit_command_table if is_bit_status else self.value_command_table
        option_names = ["alias", "alarm_delay"] if is_bit_status else ["alias", "min", "max", "static", "unit", *OPTIONS]
        row = table.rowCount()
        table.insertRow(row)
        entries = [variable, command] + [options.get(name, "") for name in option_names]
        for column, entry in enumerate(entries):
            table.setItem(row, column, QTableWidgetItem(entry))
        self.profile.set_selector(table, row, variable, command)
        if is_bit_status:
            indicators = self._parse_indicators(
                options.get("indicators", repr(defaults.get("indicators", [])))
            )
            self._set_indicator_button(table, row, indicators)

    @staticmethod
    def _parse_indicators(value):
        if not value:
            return []
        try:
            names = ast.literal_eval(value)
        except (SyntaxError, ValueError):
            names = []
        return [
            {
                "name": str(name).lstrip("*").strip(),
                "reverse": str(name).startswith("*"),
            }
            for name in names
            if str(name).lstrip("*").strip()
        ]

    @staticmethod
    def _calculate_bit_settings(indicators):
        bits = len(indicators)
        if not bits:
            return 0, ""
        displayed_bits = "".join(
            "0" if indicator["reverse"] else "1" for indicator in indicators
        )
        raw_bits = displayed_bits[::-1]
        # Status words include a leading set bit before the indicator payload.
        # The monitor later trims this marker when it keeps only ``bits`` bits.
        status_word = (1 << bits) | int(raw_bits, 2)
        return bits, format(status_word, "X")

    @staticmethod
    def _indicator_data(table, row):
        button = table.cellWidget(row, 4)
        return button.property("indicators") if button else []

    def _set_indicator_button(self, table, row, indicators):
        button = QPushButton()
        button.setProperty("indicators", indicators)
        self._refresh_indicator_button(button)
        button.clicked.connect(lambda: self._edit_indicators(button))
        table.setCellWidget(row, 4, button)

    @staticmethod
    def _refresh_indicator_button(button):
        indicators = button.property("indicators") or []
        bits, bit_static = ConfigEditor._calculate_bit_settings(indicators)
        button.setText(f"{bits} indicators - edit")
        button.setToolTip(f"bits = {bits}; bit_static = {bit_static or '-'}")

    def _edit_indicators(self, button):
        editor = IndicatorEditor(
            button.property("indicators") or [],
            self._calculate_bit_settings,
            self,
        )
        if editor.exec() == QDialog.DialogCode.Accepted:
            button.setProperty("indicators", editor.indicators())
            self._refresh_indicator_button(button)

    def add_section(self):
        name, accepted = QInputDialog.getText(self, "Add section", "Section name:")
        name = name.strip()
        if not accepted or not name:
            return
        if self.config.has_section(name):
            QMessageBox.warning(self, "Duplicate section", f"[{name}] already exists")
            return
        self._commit_current_section()
        self.config.add_section(name)
        self.section_list.addItem(name)
        self.section_list.setCurrentRow(self.section_list.count() - 1)

    def delete_section(self):
        section = self.section_list.currentItem()
        if section is None:
            return
        name = section.text()
        if name == "SETTINGS":
            QMessageBox.warning(self, "Required section", "[SETTINGS] cannot be deleted")
            return
        if QMessageBox.question(
            self, "Delete section", f"Delete [{name}]?"
        ) != QMessageBox.StandardButton.Yes:
            return
        self.config.remove_section(name)
        self.current_section = None
        self.section_list.takeItem(self.section_list.row(section))

    def use_ethernet(self):
        """Populate editable connection fields without opening a socket."""
        if not self.current_section or self.current_section == "SETTINGS":
            return
        rows = {self._cell_text(self.table, row, 0).lower(): row
                for row in range(self.table.rowCount())}
        if "protocol" in rows:
            self.table.item(rows["protocol"], 1).setText("ethernet")
        else:
            self._append_row(self.table, "protocol", "ethernet")
        address = "ip_address" if "ip_address" in rows else "address"
        for key in (address, "port"):
            if key not in rows:
                rows[key] = self.table.rowCount()
                self._append_row(self.table, key, "")
        self.table.setCurrentCell(rows[address], 1)
        self.table.editItem(self.table.currentItem())

    def add_row(self):
        if not self.current_section:
            return
        existing = {
            self.table.item(row, 0).text().strip().lower()
            for row in range(self.table.rowCount())
            if self.table.item(row, 0)
        }
        protocol = next((self._cell_text(self.table, row, 1)
                         for row in range(self.table.rowCount())
                         if self._cell_text(self.table, row, 0).lower() == "protocol"), "serial")
        missing = [key for key in communication_defaults(protocol) if key not in existing]
        key = "new_setting" if self.current_section == "SETTINGS" else (
            missing[0] if missing else "new_attribute"
        )
        self._append_row(self.table, key, "")
        row = self.table.rowCount() - 1
        self.table.setCurrentCell(row, 0)
        self.table.editItem(self.table.item(row, 0))

    def delete_rows(self):
        self._delete_selected_rows(self.table)

    def add_value_command(self):
        if not self.current_section or self.current_section == "SETTINGS":
            return
        if self.profile.kind == "f70":
            self._add_f70_measurement(False)
            return
        if self.profile.kind == "lakeshore218":
            table = self.value_command_table
            used = {self._cell_text(table, row, 0).lower() for row in range(table.rowCount())}
            channels = {table.cellWidget(row, 1).currentText() for row in range(table.rowCount())
                        if table.cellWidget(row, 1)}
            channel = next((i for i in range(1, 9) if str(i) not in channels), 1)
            name = f"input_{channel}"
            while name in used:
                name += "_new"
            prefix = "channel = " if self.profile.driver else "KRDG?"
            self._append_command_row(name, f"{prefix}{channel}")
            self.command_type_tabs.setCurrentIndex(0)
            table.setCurrentCell(table.rowCount() - 1, 0)
            table.editItem(table.currentItem())
            return
        self._add_empty_command(self.value_command_table)
        self.command_type_tabs.setCurrentIndex(0)

    def add_bit_command(self):
        if not self.current_section or self.current_section == "SETTINGS":
            return
        if self.profile.kind == "f70":
            self._add_f70_measurement(True)
            return
        self._add_empty_command(self.bit_command_table)
        self._set_indicator_button(
            self.bit_command_table, self.bit_command_table.rowCount() - 1, []
        )
        self.command_type_tabs.setCurrentIndex(1)

    def _add_f70_measurement(self, status):
        existing = {self._cell_text(table, row, 0).lower()
                    for table in (self.value_command_table, self.bit_command_table)
                    for row in range(table.rowCount())}
        available = [name for name in F70Driver.measurements
                     if (name == "status") == status and name not in existing]
        if not available:
            QMessageBox.information(self, "F70", "All available measurements are listed.")
            return
        name = available[0]
        if len(available) > 1:
            name, accepted = QInputDialog.getItem(
                self, "Add F70 measurement", "Measurement", available, 0, False
            )
            if not accepted:
                return
        source = "enabled"
        if not self.profile.driver:
            # A legacy file must still work in versions without named drivers.
            source = F70Driver().command(F70Driver.measurements[name])
            if status:
                defaults = F70Driver.measurement(name, "enabled")
                source += (f", bits = {defaults['bits']}, bit_static = {defaults['bit_static']}, "
                           f"indicators = {defaults['indicators']!r}")
        self._append_command_row(name, source)
        self.profile.configure(self)

    @staticmethod
    def _add_empty_command(table):
        row = table.rowCount()
        table.insertRow(row)
        for column in range(table.columnCount()):
            table.setItem(row, column, QTableWidgetItem(""))
        table.setItem(row, 0, QTableWidgetItem("new_variable"))
        table.setCurrentCell(row, 0)
        table.editItem(table.item(row, 0))

    def delete_commands(self):
        table = (
            self.value_command_table
            if self.command_type_tabs.currentIndex() == 0
            else self.bit_command_table
        )
        self._delete_selected_rows(table)

    @staticmethod
    def _delete_selected_rows(table):
        rows = sorted(
            {index.row() for index in table.selectionModel().selectedRows()},
            reverse=True,
        )
        for row in rows:
            table.removeRow(row)

    def save_config(self):
        temp_path = None
        try:
            self._commit_current_section()
            self._validate_structure()
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temp_name = tempfile.mkstemp(
                prefix="config-", suffix=".cfg", dir=self.config_path.parent
            )
            temp_path = Path(temp_name)
            with os.fdopen(descriptor, "w", encoding="utf-8") as stream:
                self.config.write(stream)
            # Exercise the same parser used by the logger before replacing the
            # working configuration.
            loggerConfig(str(temp_path))
            if self.config_path.exists():
                shutil.copy2(self.config_path, self.config_path.with_suffix(".cfg.bak"))
            os.replace(temp_path, self.config_path)
            temp_path = None
            self.status_label.setText(
                "Saved - the logger and monitor reload valid settings automatically"
            )
        except Exception as error:
            QMessageBox.critical(self, "Could not save configuration", str(error))
        finally:
            if temp_path is not None:
                try:
                    temp_path.unlink()
                except OSError:
                    pass

    def _validate_structure(self):
        if not self.config.has_section("SETTINGS"):
            raise ValueError("The required [SETTINGS] section is missing")
        required = {"log_interval", "log_folder_location", "save_file_size_kb"}
        missing = required.difference(self.config["SETTINGS"])
        if missing:
            raise ValueError(
                "[SETTINGS] is missing: " + ", ".join(sorted(missing))
            )


def main_func(config_path=None):
    app = QApplication.instance() or QApplication([])
    window = ConfigEditor(config_path)
    window.show()
    return app.exec()
