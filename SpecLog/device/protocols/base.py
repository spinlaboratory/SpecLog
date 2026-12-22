from abc import ABC, abstractmethod
from typing import Any, Mapping


class DeviceProtocol(ABC):
    """Transport boundary used by :class:`DeviceManager`.

    New transports, such as Ethernet, implement this interface and are added
    to DeviceManager's protocol registry. The logger never needs to access a raw
    transport connection.
    """

    @abstractmethod
    def refresh(self) -> None:
        """Refresh transport discovery state."""

    @abstractmethod
    def available_addresses(self) -> list[str]:
        """Return addresses currently reachable by this transport."""

    @abstractmethod
    def connect(self, settings: Mapping[str, Any]) -> Any:
        """Create and return a transport-specific connection."""

    @abstractmethod
    def query(
        self, connection: Any, command: str, termination: str
    ) -> str:
        """Send a command and return the decoded response."""

    @abstractmethod
    def close(self, connection: Any) -> None:
        """Close a transport-specific connection."""

    def is_available(self, address: str) -> bool:
        return address in self.available_addresses()
