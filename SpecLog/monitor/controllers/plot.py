import pyqtgraph as pg
from ..widgets.time_axis import MonitorDateAxisItem
from ..style import attach_readable_legend, make_curve_pens, update_legend_columns


class PlotController:
    def getLine(self):
        """
        Initialize plotting and get line based on name
        """
        self.date_axis = MonitorDateAxisItem(
            orientation="bottom", utcOffset=0
        )
        self.graphWidget.setAxisItems({"bottom": self.date_axis})
        self.line_by_name = {}  # {name: line}
        for name, data in self.data_by_name.items():  # loop all names
            pen = self.pen_by_name[name]  # set pen
            self.line_by_name[name] = self.graphWidget.plot(
                [], [], name=name, pen=pen
            )  # initialize data plotting and get line for each name

        self.graphWidget.setBackground("w")
        self.graphWidget.showGrid(x=True, y=True)
        self.legend = attach_readable_legend(self.graphWidget)
        self.ax = self.graphWidget.getAxis("bottom")
        self.ax.setStyle(
            tickFont=pg.QtGui.QFont("Arial", 10),
            tickTextOffset=6,
            tickTextHeight=42,
            autoExpandTextSpace=False,
        )
        # Date/time ticks use two lines, while DateAxisItem normally reserves
        # space based on its original single-line examples.
        self.ax.setHeight(52)
        self.graphWidget.getAxis("left").setStyle(
            tickFont=pg.QtGui.QFont("Arial", 10)
        )

        return True

    def getPenByName(self):
        """
        Set curve color and line style to pen

        Idea: loop color list. If color is the same, use different dash line
        1. loop the color list. e.g. 1%4 = 1 and 5%4 = 1, so the second and fifth element use the same color
        2. loop the dash list. e.g. 1//4%4 = 0 and 5//4%4 = 1, so the second element doesn't have dash line but fifth element use dash line [16, 16]

        """
        self.pen_by_name = {}  # {name: pen}
        self.pen_by_name.update(
            make_curve_pens(self.all_names, self.monitor_style)
        )

        return True

    def plot(self):
        """
        Plotting data
        """
        selected_pens = self._persistent_main_curve_pens()
        legend_before = tuple(label.text for _sample, label in self.legend.items)
        for name in self.all_names:
            if name in self.shown_list:  # plot line in shown widget
                self.line_by_name[name].setPen(selected_pens[name])
                if not self.legend.getLabel(
                    self.line_by_name[name]
                ):  # if not legend, add legend
                    self.legend.addItem(self.line_by_name[name], name)

                self.line_by_name[name].setData(self.x, self.data_by_name[name])
            else:  # hide line in hidden widget
                self.legend.removeItem(name)  # remove legend
                self.line_by_name[name].setData([], [])  # display empty line
        legend_after = tuple(label.text for _sample, label in self.legend.items)
        update_legend_columns(
            self.legend,
            len(legend_after),
            force=legend_after != legend_before,
        )

    def _persistent_main_curve_pens(self):
        """Keep each curve's style stable until that curve is unselected."""
        selected = set(self.shown_list)
        for name in tuple(self._main_curve_style_slot):
            if name not in selected:
                self._main_curve_style_slot.pop(name, None)
                self._main_curve_pen.pop(name, None)

        used_slots = set(self._main_curve_style_slot.values())
        for name in self.shown_list:
            if name in self._main_curve_style_slot:
                continue
            slot = 0
            while slot in used_slots:
                slot += 1
            slot_names = list(range(slot + 1))
            pen = make_curve_pens(slot_names, self.monitor_style)[slot]
            self._main_curve_style_slot[name] = slot
            self._main_curve_pen[name] = pen
            used_slots.add(slot)
        return self._main_curve_pen

    def livePlot(self):
        """
        Choose to plot data in live
        it is always updating

        Modification Suggestions: might add a condition: '# if self.window_length != window_length or self.line or [change_from_static_to_live]:'

        """
        window_length = self.windowLength.value()
        if self.window_length != window_length:
            self.saveDisplaySettings()  # update the window length
        self.window_length = window_length
        self.data_by_name = {
            name: val[-1 * window_length :]
            for name, val in self.all_data_by_name.items()
            if name not in ["Date", "Time"]
        }
        self.x = self.all_x[-1 * window_length :]

        return self.plot_type

    def staticPlot(self):
        if self.static_update_request:
            if self.selected_data_by_date:
                if (
                    self.time_is_valid
                ):  # only update plot when time is valid, 'OK' button is pressed, and file is not selected
                    index = self.static_index
                    self.data_by_name = {
                        name: val[index[0] : index[1]]
                        for name, val in self.all_data_by_name.items()
                        if name not in ["Date", "Time"]
                    }
                    self.x = self.all_x[index[0] : index[1]]
                    self.static_update_request = (
                        False  # just update the static figure once
                    )

            elif (
                self.selected_data_by_file
            ):  # only update when time when 'OK' button is pressed and file is selected
                self.data_by_name = {
                    name: val
                    for name, val in self.temp_data_by_name.items()
                    if name not in ["Date", "Time"]
                }
                self.x = self.temp_data_by_name["Seconds"]
                self.static_update_request = False  # just update the static figure once

        return self.plot_type
