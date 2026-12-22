"""Deterministic, hardware-free instrument scenarios."""

from dataclasses import dataclass
import math

from .base import DeviceProtocol
from ..drivers.f70 import checksum


@dataclass
class SimulatedConnection:
    settings: dict
    count: int = 0


class SimulatedProtocol(DeviceProtocol):
    def __init__(self):
        self.failed = set()

    def refresh(self):
        pass

    def available_addresses(self):
        return ["SIM"]

    def is_available(self, address):
        return True

    def connect(self, settings):
        return SimulatedConnection(settings)

    def close(self, connection):
        pass

    def query(self, connection, command, termination):
        settings = connection.settings
        scenario = settings["simulation"]
        f70 = settings["driver"] == "f70"
        name = command[:4] if f70 else command
        if command.startswith(settings["id_command"]):
            value = "SIMULATED"
        else:
            connection.count += 1
            step = connection.count
            if scenario == "timeout":
                raise TimeoutError("Simulated timeout")
            if scenario == "disconnect" or (
                scenario == "recover" and step >= 3 and id(settings) not in self.failed
            ):
                self.failed.add(id(settings))
                raise ConnectionError("Simulated disconnection")
            baseline = {"$TE1": 48, "$TE2": 28, "$TE3": 24, "$PR1": 280,
                        "KRDG?1": 40}.get(name, 4)
            variation = .05 * math.sin(step / 32) + .008 * math.sin(step / 4)
            value = f"{baseline + (step * .1 if scenario == 'ramp' else variation):.3f}"
            if name == "$STA":
                value = "0300" if scenario == "fault" else "0301"
            if scenario == "invalid":
                value = "ERR"
        if f70:
            prefix = f"{name},{value},"
            return prefix + checksum(prefix) + termination
        return value + termination
