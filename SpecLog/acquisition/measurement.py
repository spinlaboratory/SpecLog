"""Immutable acquisition records. All timestamps are Unix milliseconds."""

from collections import Counter
from dataclasses import dataclass
from enum import Enum


class Quality(str, Enum):
    OK = "ok"
    TIMEOUT = "timeout"
    DISCONNECTED = "disconnected"
    INVALID_RESPONSE = "invalid_response"
    DISABLED = "disabled"
    ERROR = "error"


@dataclass(frozen=True)
class Measurement:
    device: str
    name: str
    value: float | None
    quality: Quality
    warning: int = 0
    text: str = "nan"


@dataclass(frozen=True)
class SampleBatch:
    timestamp: int
    readings: tuple[Measurement, ...]


def channel_labels(commands, *, aliases=False):
    """Keep legacy labels where possible and qualify collisions by device."""
    labels = {
        (device, name): (info.get("alias") or name) if aliases else name
        for device, channels in commands.items()
        for name, info in channels.items()
    }
    counts = Counter(labels.values())
    used = {"Date", "Time", "Seconds"}
    for key, label in labels.items():
        if counts[label] > 1 or label in used:
            label = f"{key[0]}.{label}"
        base = label
        suffix = 2
        while label in used:
            label = f"{base}.{suffix}"
            suffix += 1
        used.add(label)
        labels[key] = label
    return labels
