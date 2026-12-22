"""Terminator-delimited instrument commands over a persistent TCP socket."""

from dataclasses import dataclass, field
from ipaddress import ip_address
import math
import socket
import time

from .base import DeviceProtocol


@dataclass
class EthernetConnection:
    stream: socket.socket
    timeout: float
    pending: bytearray = field(default_factory=bytearray)


class EthernetProtocol(DeviceProtocol):
    """Connect only to configured endpoints. Each handle owns its receive buffer."""

    MAX_RESPONSE_BYTES = 65536
    defaults = {"ip_address": None, "port": None, "timeout": 1.0}

    @staticmethod
    def endpoint(settings):
        address = settings.get("address")
        alias = settings.get("ip_address")
        if address and alias and address != alias:
            raise ValueError("Specify either address or ip_address, not conflicting values")
        try:
            host = str(ip_address(address or alias))
        except ValueError as error:
            raise ValueError("Ethernet requires a valid IPv4 or IPv6 address") from error
        port = str(settings.get("port", ""))
        if not port.isdecimal() or not 1 <= int(port) <= 65535:
            raise ValueError("Ethernet port must be an integer from 1 to 65535")
        try:
            timeout = float(settings.get("timeout", 1.0))
        except (TypeError, ValueError) as error:
            raise ValueError("Ethernet timeout must be a number of seconds") from error
        if not math.isfinite(timeout) or not 0 < timeout <= 3600:
            raise ValueError("Ethernet timeout must be positive and at most 3600 seconds")
        if not settings.get("termination", "\n"):
            raise ValueError("Ethernet requires a nonempty response terminator")
        return host, int(port), timeout

    def refresh(self):
        """TCP reachability is determined by connection and query attempts."""

    def available_addresses(self):
        return []

    def is_available(self, address):
        # No discovery or extra probe connection before the device's retry deadline.
        return bool(address)

    def connect(self, settings):
        host, port, timeout = self.endpoint(settings)
        return EthernetConnection(socket.create_connection((host, port), timeout), timeout)

    def query(self, connection, command, termination):
        ending = termination.encode()
        if not ending:
            raise ValueError("Ethernet requires a nonempty response terminator")
        stream = connection.stream
        pending = connection.pending
        deadline = time.monotonic() + connection.timeout
        stream.settimeout(connection.timeout)
        stream.sendall(command.encode() + ending)
        while True:
            index = pending.find(ending)
            if index >= 0:
                end = index + len(ending)
                frame = bytes(pending[:end])
                del pending[:end]
                return frame.decode()
            if len(pending) >= self.MAX_RESPONSE_BYTES:
                raise ValueError("Ethernet response exceeds the frame size limit")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("Timed out waiting for a complete Ethernet response")
            stream.settimeout(remaining)
            chunk = stream.recv(min(4096, self.MAX_RESPONSE_BYTES - len(pending)))
            if not chunk:
                raise ConnectionError("Ethernet connection closed before a complete response")
            pending.extend(chunk)

    def close(self, connection):
        connection.stream.close()
