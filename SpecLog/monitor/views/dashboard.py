import os
import csv
from PySide6.QtWidgets import QGroupBox, QVBoxLayout, QCheckBox
from PySide6 import QtCore, QtWidgets
import pyqtgraph as pg


red = "QCheckBox::indicator {\nwidth:10px;\nheight:10px;\nborder-radius:7px;\n}\n\nQCheckBox::indicator:unchecked {\nbackground-color:red;\nborder:2px solid white;\n}\n"
green = "QCheckBox::indicator {\nwidth:10px;\nheight:10px;\nborder-radius:7px;\n}\n\nQCheckBox::indicator:unchecked {\nbackground-color:green;\nborder:2px solid white;\n}\n"


class Dashboard:
    def _configure_monitor_items_ui(self):
        """Replace the legacy shown/hidden lists with one checkbox list."""
        for widget in (
            self.hiddenListWidget,
            self.Shown,
            self.Hidden,
            self.hiddenToShown,
            self.shownToHidden,
        ):
            self.gridLayout.removeWidget(widget)
            widget.hide()
        self.gridLayout.removeWidget(self.shownListWidget)
        self.shownListWidget.setMinimumSize(0, 0)
        self.shownListWidget.setMaximumSize(16777215, 16777215)
        self.shownListWidget.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.NoSelection
        )
        self.gridLayout.addWidget(self.shownListWidget, 0, 0, 5, 3)
        self.groupBox_2.setTitle("Live measurements")
        self.groupBox_2.setMinimumHeight(160)
        self.groupBox_2.setMaximumHeight(340)
        self.groupBox_4.setMinimumWidth(300)
        self.groupBox_3.setMinimumWidth(260)
        self.warningText.setMinimumWidth(150)
        self.warningText.setMaximumWidth(16777215)
        self.systemStatus.setStyleSheet(self.systemStatus.styleSheet()
                                        .replace("40px", "18px").replace("22px", "10px")
                                        .replace("20pt", "13pt"))
        self.systemStatus.setMinimumWidth(96)
        self.systemStatus.setMaximumWidth(16777215)
        self.readout_labels = {}

    def _populate_monitor_items(self):
        """Populate main-plot choices using the Data Selection checkbox style."""
        self.shownListWidget.blockSignals(True)
        self.shownListWidget.clear()
        self.readout_labels.clear()
        shown = set(self.shown_list)
        for name in self.all_names:
            if name in self.ignore_list:
                continue
            item = QtWidgets.QListWidgetItem(name)
            item.setFlags(
                item.flags()
                | QtCore.Qt.ItemFlag.ItemIsUserCheckable
                | QtCore.Qt.ItemFlag.ItemIsEnabled
            )
            item.setCheckState(
                QtCore.Qt.CheckState.Checked
                if name in shown
                else QtCore.Qt.CheckState.Unchecked
            )
            item.setForeground(pg.mkColor("black"))
            self.shownListWidget.addItem(item)
            value = QtWidgets.QLabel()
            value.setAlignment(QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter)
            value.setAttribute(QtCore.Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            value.setTextFormat(QtCore.Qt.TextFormat.PlainText)
            value.setContentsMargins(0, 0, 6, 0)
            self.shownListWidget.setItemWidget(item, value)
            self.readout_labels[name] = value
        self.shownListWidget.blockSignals(False)
        self.refresh_readouts()

    def refresh_readouts(self):
        data = self.latest_data or {}
        for name, label in self.readout_labels.items():
            value = data.get(name)
            quality, level = self.sample_status.get(name, ("", 0))
            text = "?" if self._is_missing(value) else f"{value:g} {self.units.get(name, '')}"
            if label.text() == text.strip() and label.toolTip() == quality and label.property("level") == level:
                continue
            label.setProperty("level", level)
            label.setText(text.strip())
            label.setToolTip(quality)
            color = ("#10666b", "#965000", "#aa2524")[level]
            label.setStyleSheet(f"color:{color}; font-weight:600")

    def _monitor_item_changed(self, _item):
        shown = []
        hidden = []
        for index in range(self.shownListWidget.count()):
            item = self.shownListWidget.item(index)
            if item.checkState() == QtCore.Qt.CheckState.Checked:
                shown.append(item.text())
            else:
                hidden.append(item.text())
        self.shown_list = shown
        self.hidden_list = hidden
        self.saveDisplaySettings()
        # Apply curves and legend as one visual update. Otherwise the timer can
        # paint the temporary layout left by removing a legend entry.
        self.graphWidget.setUpdatesEnabled(False)
        try:
            self.plot()
            self.graphWidget.plotItem.layout.activate()
        finally:
            self.graphWidget.setUpdatesEnabled(True)
            self.graphWidget.viewport().update()

    def saveDisplaySettings(self):
        """
        This will save hidden and shown items and window length in the file called 'display_settings.txt'
        format:
        1st line: 'hidden[, item1][, item2]....'
        2nd line: 'shown[, item3][, item4]....'
        3rd line: 'window length,[window_length]'
        """

        with open(os.path.join(self.file_dir, "display_settings.txt"), "w", newline="") as f:
            csv.writer(f).writerows([
                ["hidden", *self.hidden_list],
                ["shown", *self.shown_list],
                ["ignore", *self.ignore_list],
                ["window length", self.windowLength.text()],
            ])

        return True

    def loadDisplaySettings(self):
        """
        This will load hidden item and shown item settings
        return True if loading successfully, else False
        """

        self.hidden_list = []
        self.shown_list = []
        self.ignore_list =[]
        if "display_settings.txt" in os.listdir(self.file_dir):
            try:
                with open(
                    os.path.join(self.file_dir, "display_settings.txt"), "r"
                ) as f:
                    hidden_list = next(csv.reader(f), [])[1:]
                    shown_list = next(csv.reader(f), [])[1:]
                    ignore_list = next(csv.reader(f), [])[1:]
                    window_parts = next(csv.reader(f), [])
                    self.windowLength.setValue(int(window_parts[1]))
            except (OSError, ValueError, IndexError):
                self.debugLogger.exception("Invalid display settings; using defaults")
                self.hidden_list = self.all_names.copy()
                self.ignore_list = [
                    name for name in self.hidden_list
                    if name in self.bit_channels
                ]
                self.hidden_list = [
                    name for name in self.hidden_list if name not in self.ignore_list
                ]
                return False
            for name in self.all_names:
                if name in shown_list:
                    self.shown_list.append(name)
                elif name in hidden_list:  # in the case that the item is hidden or hasn't been set up
                    self.hidden_list.append(name)
                elif name in ignore_list or name in self.bit_channels:
                    self.ignore_list.append(name)
                else:
                    self.hidden_list.append(name)
            return True
        else:  # if the file not exist, copy all names to hidden list
            self.hidden_list = self.all_names.copy()
            for name in self.all_names:
                if name in self.bit_channels:
                    self.ignore_list.append(self.hidden_list.pop(self.hidden_list.index(name)))
            return False

    def hideItems(self):
        """
        Move items from shown list to hidden list, and from shown widget to hidden widget
        """
        selected = self.shownListWidget.selectedItems()  # multi selection
        for item in selected:
            row = self.shownListWidget.row(item)  # get row
            self.hiddenListWidget.addItem(
                self.shownListWidget.takeItem(row)
            )  # remove item from shown widget to hidden widget
            self.shown_list.remove(item.text())  # add the item from hidden list
            self.hidden_list.append(item.text())  # remove the item to the shown list

        self.saveDisplaySettings()  # save current setting
        return True

    def showItems(self):
        """
        Move items from hidden list to shown list, and from hidden widget to shown widget
        """

        selected = self.hiddenListWidget.selectedItems()  # multi selection
        for item in selected:
            row = self.hiddenListWidget.row(item)  # get row
            self.shownListWidget.addItem(
                self.hiddenListWidget.takeItem(row)
            )  # remove item from hidden widget to shown widget
            self.hidden_list.remove(item.text())  # remove the item from hidden list
            self.shown_list.append(item.text())  # add the item to the shown list

        self.saveDisplaySettings()  # save current setting
        return True

    def setLEDIndicator(self):
        """
        Set indicators based on the number of devices and status of devices
        """
        self.status_names = {} # the list to store what need to be shown as status
        self.indicator_dictionary = {}
        self.status = {False: red, True: green}
        self.logger_status = {
            state: (
                "QCheckBox { font-size: 13pt; }"
                "QCheckBox::indicator {"
                "width:18px; height:18px; border-radius:10px; }"
                "QCheckBox::indicator:unchecked {"
                f"background-color:{'green' if state else 'red'};"
                "border:2px solid white; }"
            )
            for state in (False, True)
        }

        logger_led = QCheckBox("Logger", self.groupBox_3)
        logger_led.setCheckable(False)
        logger_led.setStyleSheet(self.logger_status[False])
        self.systemStatusLayout.addWidget(logger_led)
        self.indicator_dictionary["Logger"] = logger_led

        status_layout = QVBoxLayout()
        connections_group = QGroupBox("Connections", self.groupBox_6)
        connections_layout = QVBoxLayout(connections_group)
        readings_group = QGroupBox("Readings", self.groupBox_6)
        readings_layout = QVBoxLayout(readings_group)
        has_readings = False

        for device in self.device_config:
            led = QCheckBox(device, connections_group)
            led.setCheckable(False)
            led.setStyleSheet(self.status[False])
            connections_layout.addWidget(led)
            self.indicator_dictionary[device] = led
            self.status_names[device] = []
            device_readings_group = QGroupBox(device, readings_group)
            device_readings_layout = QVBoxLayout(device_readings_group)
            device_has_readings = False
            for name, info in self.commands[device].items():
                if info['indicators']:
                    self.status_names[device].append(name)
                    for indicator in info['indicators']:
                        has_readings = True
                        device_has_readings = True
                        led = QCheckBox(indicator, device_readings_group)
                        led.setCheckable(False)
                        led.setStyleSheet(self.status[False])
                        device_readings_layout.addWidget(led)
                        self.indicator_dictionary[device, name, indicator] = led
            if device_has_readings:
                readings_layout.addWidget(device_readings_group)
            else:
                device_readings_group.hide()
                device_readings_group.deleteLater()

        if not has_readings:
            readings_layout.addWidget(
                QtWidgets.QLabel("No bit readings configured")
            )
        status_layout.addWidget(connections_group)
        status_layout.addWidget(readings_group)
        status_layout.addStretch()
        panel = QtWidgets.QWidget()
        panel.setLayout(status_layout)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(panel)
        scroll.setMinimumHeight(140)
        scroll.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        box = QVBoxLayout(self.groupBox_6)
        box.addWidget(scroll)
