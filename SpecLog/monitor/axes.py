"""Date and time axes for live and historical plots."""

from datetime import datetime, timezone
import math

import pyqtgraph as pg


class MonitorDateAxisItem(pg.DateAxisItem):
    """Adaptive date axis whose time labels always retain the date."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # DateAxisItem estimates density from short, time-only examples. Our
        # two-line labels are wider, so use their real worst-case footprint.
        for zoom_level in self.zoomLevels.values():
            zoom_level.exampleText = "2026-08-05\n23:59"
        # Permit centered labels near the left and right edges to extend into
        # the plot margins instead of suppressing both labels on narrow views.
        self.setStyle(hideOverlappingLabels=70)

    def tickStrings(self, values, scale, spacing):
        labels = []
        for value in values:
            try:
                date_time = datetime.fromtimestamp(value, timezone.utc)
                if spacing < 1:
                    label = date_time.strftime("%Y-%m-%d\n%H:%M:%S.%f")[:-3]
                elif spacing < 60:
                    label = date_time.strftime("%Y-%m-%d\n%H:%M:%S")
                elif spacing < 24 * 60 * 60:
                    label = date_time.strftime("%Y-%m-%d\n%H:%M")
                else:
                    label = date_time.strftime("%Y-%m-%d")
            except (OverflowError, OSError, ValueError):
                label = ""
            labels.append(label)
        return labels

    def tickValues(self, minVal, maxVal, size):
        levels = super().tickValues(minVal, maxVal, size)
        if any(values for _spacing, values in levels) or maxVal <= minVal:
            return levels
        # PyQtGraph may return no ticks when a narrow axis cannot fit its
        # preferred calendar interval. Always retain one centered reference.
        spacing = maxVal - minVal
        return [(spacing, [(minVal + maxVal) / 2])]


class TimeOnlyAxisItem(MonitorDateAxisItem):
    """Historical-window axis; the date range is displayed in the title."""

    def tickStrings(self, values, scale, spacing):
        labels = []
        for value in values:
            try:
                date_time = datetime.fromtimestamp(value, timezone.utc)
                label = date_time.strftime(
                    "%H:%M:%S" if spacing < 60 else "%H:%M"
                )
            except (OverflowError, OSError, ValueError):
                label = ""
            labels.append(label)
        return labels

    def tickValues(self, minVal, maxVal, size):
        """Use uniform clock intervals instead of calendar-day boundaries."""
        span = maxVal - minVal
        if span <= 0:
            return []
        target_ticks = max(4, min(10, int(size / 90)))
        desired = span / target_ticks
        intervals = [
            1,
            2,
            5,
            10,
            15,
            30,
            60,
            2 * 60,
            5 * 60,
            10 * 60,
            15 * 60,
            30 * 60,
            60 * 60,
            2 * 60 * 60,
            3 * 60 * 60,
            6 * 60 * 60,
            12 * 60 * 60,
            24 * 60 * 60,
        ]
        spacing = next(
            (interval for interval in intervals if interval >= desired),
            intervals[-1] * math.ceil(desired / intervals[-1]),
        )
        first = math.ceil(minVal / spacing) * spacing
        count = max(0, math.floor((maxVal - first) / spacing) + 1)
        values = [first + index * spacing for index in range(count)]
        return [(spacing, values)]
