"""Measurement selectors for driver-backed and legacy instrument sections."""

import re

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QComboBox

from ..device.drivers import F70Driver


class MeasurementProfile:
    def __init__(self, section, driver):
        self.driver = driver.lower()
        # Older files identify these instruments only by section name.
        self.kind = self.driver or {
            "f70": "f70", "model218e": "lakeshore218"
        }.get(section.lower(), "generic")

    def configure(self, editor):
        status_tab = editor.command_type_tabs
        show_status = self.kind != "lakeshore218" or editor.bit_command_table.rowCount() > 0
        status_tab.setTabVisible(1, show_status)
        if not show_status:
            status_tab.setCurrentIndex(0)
        if self.kind == "f70":
            heading = "State"
            hint = ("Enable the measurements you want to log. Select Status Indicators to edit alarms."
                    if self.driver else "Add or remove F70 measurements. Existing device settings are preserved.")
        elif self.kind == "lakeshore218":
            heading = "Channel"
            hint = "Choose input 1–8 for each temperature. Enter a variable name and an optional display alias."
        else:
            heading = "Raw command"
            hint = "Enter the instrument query for each measurement."
        editor.measurement_hint.setText(hint)
        for table in (editor.value_command_table, editor.bit_command_table):
            # Legacy F70 files have no per-row enable flag. Only listed rows run.
            fixed = self.kind == "f70" and not self.driver and all(
                table.cellWidget(row, 1) is not None for row in range(table.rowCount())
            )
            table.setColumnHidden(1, fixed)
            table.horizontalHeaderItem(1).setText(heading)
            table.setColumnWidth(0, 225 if self.kind == "f70" else 140)
            table.setColumnWidth(1, 115)

    def set_selector(self, table, row, variable, source):
        """Use item data for serialization so legacy wire commands survive edits."""
        choices = []
        if self.kind == "f70" and variable in F70Driver.measurements:
            mnemonic = F70Driver.measurements[variable]
            if self.driver and source.lower() in ("enabled", "disabled"):
                choices = [("Enabled", "enabled"), ("Disabled", "disabled")]
                source = source.lower()
            elif source in (mnemonic, F70Driver().command(mnemonic)):
                choices = [("Enabled", source)]
                if self.driver:
                    choices.append(("Disabled", "disabled"))
            if choices:
                item = table.item(row, 0)
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        elif self.kind == "lakeshore218":
            match = re.fullmatch(r"(channel\s*=\s*|KRDG\?\s*)([1-8])", source, re.I)
            if match or (self.driver and source.lower() == "disabled"):
                prefix = match[1] if match else "channel = "
                choices = [(str(i), f"{prefix}{i}") for i in range(1, 9)]
                if self.driver:
                    choices.append(("Disabled", "disabled"))
                    if not match:
                        source = "disabled"
        if not choices:
            return  # Generic devices and custom raw queries retain a text field.
        selector = QComboBox()
        for label, value in choices:
            selector.addItem(label, value)
        selector.setCurrentIndex(selector.findData(source))
        selector.setEnabled(len(choices) > 1)
        table.setCellWidget(row, 1, selector)
