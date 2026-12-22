"""Connection lifecycle for one configured instrument."""

from dataclasses import dataclass
import threading
import time
from typing import Any, Mapping

from .drivers import DRIVERS
from .protocols import DeviceProtocol


@dataclass
class DeviceState:
    """Field names also form the legacy device_info entry."""

    protocol: DeviceProtocol
    protocol_name: str
    config_status: bool
    id_command: str
    termination: str
    was_available: bool
    state: str
    device: Any = None
    status: bool = False
    last_error: str | None = None
    retry_count: int = 0
    next_retry_time: float = 0.0


class Device:
    """Own one connection, its identification check and its retry schedule."""

    def __init__(
        self,
        name: str,
        settings: Mapping[str, Any],
        protocol: DeviceProtocol,
        debug_logger,
        retry_max_seconds: float = 30.0,
        stabilization_seconds: float = 1.0,
    ):
        self.name = name
        self.settings = settings
        self.address = settings.get("address") or settings.get("ip_address")
        self.driver = DRIVERS[settings.get('driver', 'generic')]()
        self.logger = debug_logger
        self.retry_max_seconds = retry_max_seconds
        self.stabilization_seconds = stabilization_seconds
        self._lock = threading.RLock()
        enabled = settings["device_status"]
        self.info = DeviceState(
            protocol=protocol,
            protocol_name=settings.get("protocol", "serial").lower(),
            config_status=enabled,
            id_command=settings["id_command"],
            termination=settings["termination"],
            was_available=protocol.is_available(self.address),
            state="disconnected" if enabled else "disabled",
        )

    def _disconnect(self, error=None):
        info = self.info
        if info.device is not None:
            try:
                info.protocol.close(info.device)
            except Exception as exc:
                self.logger.warning("Failed to close device %s: %s", self.name, exc)
        info.device = None
        info.status = False
        info.last_error = str(error) if error is not None else None
        if error is not None and info.config_status:
            delay = min(self.retry_max_seconds, 2 ** info.retry_count)
            info.retry_count += 1
            info.next_retry_time = time.monotonic() + delay
            info.state = "retry_wait"
        else:
            info.state = "disconnected" if info.config_status else "disabled"

    def connect(self) -> bool:
        """Open and identify the instrument before clearing any retry delay."""
        with self._lock:
            info = self.info
            if not info.config_status:
                return False
            if info.device is not None:
                return info.status
            info.state = "connecting"
            try:
                info.device = info.protocol.connect(self.settings)
            except Exception as error:
                self.logger.error(
                    "Could not open device %s at %s: %s",
                    self.name, self.address, error,
                )
                self._disconnect(error)
                return False
            info.status = True
            if not self.check_status(init=True):
                return False
            info.state = "connected"
            info.last_error = None
            info.retry_count = 0
            info.next_retry_time = 0.0
            return True

    def query(self, command: str) -> str:
        with self._lock:
            info = self.info
            if not info.status or info.device is None:
                raise ConnectionError(f"Device {self.name!r} is not connected")
            try:
                frame = self.driver.command(command)
                response = info.protocol.query(info.device, frame, info.termination)
                if not response or not response.strip():
                    raise TimeoutError("Empty instrument response")
                return self.driver.response(frame, response)
            except Exception as error:
                self.logger.error("Device %s query failed: %s", self.name, error)
                self._disconnect(error)
                raise

    def check_status(self, init: bool = False) -> bool:
        with self._lock:
            if not self.info.config_status or self.info.device is None:
                self.info.status = False
                return False
            try:
                response = self.query(self.info.id_command)
            except Exception as error:
                self.logger.warning("%s is disconnected: %s", self.name, error)
                return False
            if init:
                self.logger.info("get %s from device %s", response, self.name)
            return True

    def reconnect(self) -> bool:
        """Return True only when this call restored a connection."""
        with self._lock:
            info = self.info
            if not info.config_status:
                return False
            if not info.protocol.is_available(self.address):
                if info.device is not None:
                    self._disconnect("device is no longer available")
                info.was_available = False
                return False

            now = time.monotonic()
            if not info.was_available:
                # A newly enumerated COM port may not be ready to open.
                info.next_retry_time = max(
                    info.next_retry_time, now + self.stabilization_seconds
                )
                info.was_available = True
            if info.device is not None and not info.status:
                self._disconnect(info.last_error or "invalid connection")
            return info.device is None and now >= info.next_retry_time and self.connect()

    def close(self) -> None:
        with self._lock:
            self._disconnect()
