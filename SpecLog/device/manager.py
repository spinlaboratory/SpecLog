"""Discovery and coordination of configured instruments."""

import threading

from .device import Device
from .protocols import DeviceProtocol, SerialProtocol


class DeviceManager:
    def __init__(
        self,
        config,
        debug_logger,
        protocols=None,
        retry_max_seconds: float = 30.0,
        stabilization_seconds: float = 1.0,
    ):
        self.debug_logger = debug_logger
        self.device_config = config.devices
        self.retry_max_seconds = retry_max_seconds
        self.stabilization_seconds = stabilization_seconds
        self._lock = threading.RLock()
        if protocols is None:
            serial_protocol = SerialProtocol()
            protocols = {
                "serial": serial_protocol,
                "usb": serial_protocol,
            }
        self.protocols = {
            name.lower(): protocol for name, protocol in protocols.items()
        }
        self.devices: dict[str, Device] = {}
        self._getPorts()
        for name, settings in self.device_config.items():
            protocol_name = settings.get("protocol", "serial").lower()
            if protocol_name not in self.protocols:
                raise ValueError(
                    f"Unknown protocol {protocol_name!r} for device {name!r}"
                )
            self.devices[name] = Device(
                name, settings, self.protocols[protocol_name], debug_logger,
                retry_max_seconds, stabilization_seconds,
            )

        # Keep mutable legacy entries backed by the actual per-device state.
        self.device_info = {
            name: vars(device.info) for name, device in self.devices.items()
        }
        for device in self.devices.values():
            if device.info.was_available:
                device.connect()

    def register_protocol(self, name: str, protocol: DeviceProtocol) -> None:
        """Register or replace a transport for subsequently configured devices."""
        self.protocols[name.lower()] = protocol

    def _getPorts(self):
        """Refresh transports and retain the legacy serial-address attribute."""
        # The USB and serial names normally refer to the same instance.
        unique_protocols = {id(item): item for item in self.protocols.values()}
        for protocol in unique_protocols.values():
            protocol.refresh()
        serial_protocol = self.protocols.get("serial")
        self.deviceAddresses = (
            serial_protocol.available_addresses() if serial_protocol else []
        )
        return True

    def query(self, name: str, command: str) -> str:
        with self._lock:
            return self.devices[name].query(command)

    def checkDeviceStatus(self, name: str | None = None, init: bool = False):
        with self._lock:
            if name is not None:
                return self.devices[name].check_status(init)
            for device in self.devices.values():
                if device.check_status(init):
                    self.debug_logger.info("%s is valid and connected", device.name)
                else:
                    self.debug_logger.warning(
                        "%s is invalid; check its connection and settings", device.name
                    )

    def reconnectDevices(self) -> bool:
        with self._lock:
            self._getPorts()
            reconnected = False
            for device in self.devices.values():
                if device.reconnect():
                    reconnected = True
            return reconnected

    def close(self) -> None:
        with self._lock:
            for device in self.devices.values():
                device.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
