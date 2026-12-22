"""Shared alarm semantics for live acquisition and legacy CSV display."""

import math
from dataclasses import dataclass

OPTIONS = ("warning_low", "warning_high", "hysteresis", "alarm_delay", "rate_limit")


def validate(info):
    for key in (*OPTIONS, "min", "max", "static"):
        value = info.get(key)
        if value is not None and (not isinstance(value, (float, int)) or not math.isfinite(value)):
            raise ValueError(f"{key} must be a finite number")
    for key in ("hysteresis", "alarm_delay", "rate_limit"):
        if info.get(key, 0) < 0:
            raise ValueError(f"{key} cannot be negative")
    bounds = [info[k] for k in ("min", "warning_low", "warning_high", "max")
              if info.get(k) is not None]
    if bounds != sorted(bounds):
        raise ValueError("Expected min <= warning_low <= warning_high <= max")


def numeric_rule(value, info, previous="", rate=None):
    low, high = info.get("min"), info.get("max")
    margin = info.get("hysteresis", 0)
    if info.get("static") is not None and value != info["static"]:
        return 2, "static"
    if low is not None and value < low + (margin if previous == "low" else 0):
        return 2, "low"
    if high is not None and value > high - (margin if previous == "high" else 0):
        return 2, "high"
    if rate is not None and info.get("rate_limit") is not None and abs(rate) > info["rate_limit"]:
        return 2, "rate"
    warn_low = info.get("warning_low", None if low is None else low + abs(low) * .05)
    warn_high = info.get("warning_high", None if high is None else high - abs(high) * .05)
    if warn_low is not None and value <= warn_low + (margin if previous == "warning_low" else 0):
        return 1, "warning_low"
    if warn_high is not None and value >= warn_high - (margin if previous == "warning_high" else 0):
        return 1, "warning_high"
    return 0, ""


@dataclass
class AlarmState:
    level: int = 0
    reason: str = ""
    pending: str = ""
    since: int = 0
    previous: float | None = None
    timestamp: int = 0

    def evaluate(self, reading, info, now):
        value = reading.value
        rate = None
        if value is not None and self.previous is not None and now > self.timestamp:
            rate = (value - self.previous) * 1000 / (now - self.timestamp)
        self.previous, self.timestamp = value, now
        if reading.quality == "disabled":
            level, reason = 0, ""
        elif reading.quality != "ok":
            level, reason = 2, reading.quality.value
        elif info.get("bits") or info.get("indicators") or info.get("bit_static") is not None:
            level, reason = reading.warning, "bits" if reading.warning else ""
        else:
            level, reason = numeric_rule(value, info, self.reason, rate)
        if level > self.level and info.get("alarm_delay", 0):
            if reason != self.pending or now < self.since:
                self.pending, self.since = reason, now
            if now - self.since < info["alarm_delay"] * 1000:
                return False
        self.pending, self.since = "", 0
        changed = (self.level, self.reason) != (level, reason)
        self.level, self.reason = level, reason
        return changed
