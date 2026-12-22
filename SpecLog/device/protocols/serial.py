from typing import Any, Mapping

import serial
import serial.tools.list_ports

from .base import DeviceProtocol


class SerialProtocol(DeviceProtocol):
    """USB/COM serial implementation of the device transport interface."""

    PARITIES = {
        None: None,
        0: serial.PARITY_NONE,
        1: serial.PARITY_ODD,
        2: serial.PARITY_EVEN,
        3: serial.PARITY_MARK,
        4: serial.PARITY_SPACE,
    }
    STOP_BITS = {
        None: None,
        10: serial.STOPBITS_ONE,
        15: serial.STOPBITS_ONE_POINT_FIVE,
        20: serial.STOPBITS_TWO,
    }

    def __init__(self):
        self._addresses = []
        self.refresh()

    def refresh(self) -> None:
        self._addresses = [
            port for port, _description, _hwid
            in sorted(serial.tools.list_ports.comports())
        ]

    def available_addresses(self) -> list[str]:
        return list(self._addresses)

    def connect(self, settings: Mapping[str, Any]):
        parity = self.PARITIES.get(settings["parity"])
        stop_bits = self.STOP_BITS.get(settings["stop_bits"])
        if settings["parity"] not in self.PARITIES:
            raise ValueError("Invalid serial parity")
        if settings["stop_bits"] not in self.STOP_BITS:
            raise ValueError("Invalid serial stop bits")

        options = {
            "port": settings["address"],
            "timeout": 1,
            "write_timeout": 1,
            "baudrate": settings["baud_rate"],
            "bytesize": settings["data_bits"],
            "xonxoff": bool(settings["flow_control"]),
        }
        if parity is not None:
            options["parity"] = parity
        if stop_bits is not None:
            options["stopbits"] = stop_bits
        return serial.Serial(**options)

    def query(self, connection, command: str, termination: str) -> str:
        try:
            connection.write((command + termination).encode())
        except serial.SerialTimeoutException as error:
            raise TimeoutError("Serial write timed out") from error
        ending = termination.encode()
        response = connection.read_until(ending)
        if not response or not response.endswith(ending):
            raise TimeoutError("Missing or incomplete serial response")
        return response.decode()

    def close(self, connection) -> None:
        connection.close()
