"""Collect independent devices concurrently, serializing each device's commands."""

from concurrent.futures import ThreadPoolExecutor
import time

from .measurement import Measurement, Quality, SampleBatch
from .validator import MeasurementProcessor


class AcquisitionManager:
    def __init__(self, devices, commands, logger):
        self.devices = devices
        self.commands = commands
        self.logger = logger
        self.processor = MeasurementProcessor()
        self.pool = ThreadPoolExecutor(max_workers=max(1, len(commands)))

    def _collect(self, name):
        device = self.devices.devices[name]
        try:
            device.reconnect()
        except Exception:
            self.logger.exception("Discovery failed for %s", name)
        readings = []
        for channel, info in self.commands[name].items():
            if not device.info.config_status:
                quality = Quality.DISABLED
            elif not device.info.status:
                quality = Quality.DISCONNECTED
            else:
                try:
                    response = device.query(info["command"])
                except TimeoutError:
                    quality = Quality.TIMEOUT
                except UnicodeError:
                    quality = Quality.INVALID_RESPONSE
                except (ConnectionError, OSError):
                    quality = Quality.DISCONNECTED
                except Exception:
                    quality = Quality.ERROR
                else:
                    readings.append(self.processor.process(
                        name, channel, response, device.settings, info
                    ))
                    continue
            warning = 0 if quality == Quality.DISABLED else 2
            readings.append(Measurement(name, channel, None, quality, warning))
        return readings

    def acquire(self):
        timestamp = time.time_ns() // 1_000_000
        try:
            self.devices.refresh()
        except Exception:
            self.logger.exception("Transport refresh failed")
        groups = self.pool.map(self._collect, self.commands)
        return SampleBatch(timestamp, tuple(item for group in groups for item in group))

    def close(self):
        self.pool.shutdown(wait=True)
        self.devices.close()
