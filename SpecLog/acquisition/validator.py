"""Parse instrument fields and evaluate quality separately from alarms."""

import math

from ..alarms.rules import numeric_rule
from .measurement import Measurement, Quality


class MeasurementProcessor:
    @staticmethod
    def field(response, delimiter, index):
        return response.split(delimiter or None)[index].strip()

    def process(self, device, name, response, settings, info):
        try:
            text = self.field(response, settings["delimiter"], settings["index"])
            if info.get("bits") or info.get("indicators") or info.get("bit_static") is not None:
                number = int(text, 16)
                if number < 0:
                    raise ValueError("Negative bit field")
                target = info.get("bit_static")
                bits = info.get("bits")
                mask = (1 << bits) - 1 if bits else -1
                alarm = target is not None and (number & mask) != (int(target, 16) & mask)
                # SQLite REAL holds the numeric interpretation. Keep exact bits in text.
                return Measurement(device, name, float(number), Quality.OK, 2 if alarm else 0, text)
            value = float(text)
            if not math.isfinite(value):
                raise ValueError("Non-finite reading")
            warning = self.warning_level(value, info)
            return Measurement(device, name, value, Quality.OK, warning, text)
        except (ValueError, TypeError, IndexError, AttributeError, OverflowError):
            return Measurement(device, name, None, Quality.INVALID_RESPONSE, 2)

    @staticmethod
    def warning_level(value, info):
        return numeric_rule(value, info)[0]
