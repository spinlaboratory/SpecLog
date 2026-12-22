import logging
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from SpecLog.device import DEVICE, Device, DeviceManager, DeviceProtocol


class DeviceProtocolTests(unittest.TestCase):
    class FakeEthernetProtocol(DeviceProtocol):
        def __init__(self):
            self.addresses = ["192.0.2.10:5025"]
            self.connections = []
            self.queries = []
            self.closed = []
            self.fail_queries = False

        def refresh(self):
            pass

        def available_addresses(self):
            return list(self.addresses)

        def connect(self, settings):
            connection = object()
            self.connections.append((settings, connection))
            return connection

        def query(self, connection, command, termination):
            self.queries.append((connection, command, termination))
            if self.fail_queries:
                raise OSError("connection became unusable")
            return "FAKE,DEVICE\n"

        def close(self, connection):
            self.closed.append(connection)

    @patch("SpecLog.device.device.time.monotonic")
    def test_devices_recover_independently_after_port_changes(self, now):
        protocol = self.FakeEthernetProtocol()
        protocol.addresses = ["A", "B", "C"]
        config = SimpleNamespace(devices={
            address: dict(device_status=address != "C", address=address,
                          id_command="ID?", termination="\n")
            for address in protocol.addresses
        })
        now.return_value = 10
        with DeviceManager(config, Mock(), {"serial": protocol},
                           stabilization_seconds=2) as manager:
            first, second, disabled = manager.devices.values()
            self.assertIsInstance(first, Device)
            self.assertEqual(disabled.info.state, "disabled")
            self.assertEqual(len(protocol.connections), 2)
            original = second.info.device
            protocol.addresses.remove("A")
            self.assertFalse(manager.reconnectDevices())
            self.assertEqual(first.info.state, "retry_wait")
            self.assertEqual(second.query("READ?"), "FAKE,DEVICE\n")
            protocol.addresses.append("A")
            now.return_value = 11
            self.assertFalse(manager.reconnectDevices())
            now.return_value = 13
            self.assertTrue(manager.reconnectDevices())
            self.assertIs(second.info.device, original)
            self.assertEqual(first.info.retry_count, 0)
            self.assertEqual(len(protocol.connections), 3)
        self.assertEqual(len(protocol.closed), 3)

    def test_failed_identification_retries_all_devices(self):
        protocol = self.FakeEthernetProtocol()
        protocol.addresses = ["A", "B"]
        protocol.fail_queries = True
        config = SimpleNamespace(devices={
            address: dict(device_status=True, address=address,
                          id_command="ID?", termination="\n")
            for address in protocol.addresses
        })
        with DeviceManager(config, Mock(), {"serial": protocol},
                           retry_max_seconds=0) as manager:
            self.assertEqual(len(protocol.closed), 2)
            protocol.fail_queries = False
            self.assertTrue(manager.reconnectDevices())
            for device in manager.devices.values():
                self.assertEqual(device.info.state, "connected")
                self.assertEqual(device.info.retry_count, 0)

    def test_device_uses_injected_protocol_for_connect_and_query(self):
        ethernet = self.FakeEthernetProtocol()
        config = SimpleNamespace(
            devices={
                "network_device": {
                    "device_status": True,
                    "protocol": "ETHERNET",
                    "address": "192.0.2.10:5025",
                    "id_command": "*IDN?",
                    "termination": "\n",
                }
            }
        )

        devices = DEVICE(
            config,
            Mock(spec=logging.Logger),
            protocols={"ethernet": ethernet},
        )

        self.assertEqual(
            devices.query("network_device", "MEASURE?"), "FAKE,DEVICE\n"
        )
        self.assertEqual(len(ethernet.connections), 1)
        self.assertEqual(
            [query[1] for query in ethernet.queries], ["*IDN?", "MEASURE?"]
        )

    def test_failed_handle_is_closed_and_reopened_with_port_still_visible(self):
        ethernet = self.FakeEthernetProtocol()
        config = SimpleNamespace(
            devices={
                "network_device": {
                    "device_status": True,
                    "protocol": "ethernet",
                    "address": "192.0.2.10:5025",
                    "id_command": "*IDN?",
                    "termination": "\n",
                }
            }
        )
        devices = DEVICE(
            config,
            Mock(spec=logging.Logger),
            protocols={"ethernet": ethernet},
            stabilization_seconds=0,
        )
        failed_connection = devices.device_info["network_device"]["device"]

        ethernet.fail_queries = True
        with self.assertRaises(OSError):
            devices.query("network_device", "MEASURE?")

        info = devices.device_info["network_device"]
        self.assertIsNone(info["device"])
        self.assertEqual(info["state"], "retry_wait")
        self.assertEqual(ethernet.closed, [failed_connection])

        ethernet.fail_queries = False
        info["next_retry_time"] = 0
        self.assertTrue(devices.reconnectDevices())
        self.assertEqual(info["state"], "connected")
        self.assertEqual(info["retry_count"], 0)
        self.assertEqual(len(ethernet.connections), 2)

        devices.close()
        self.assertIsNone(info["device"])
        self.assertEqual(info["state"], "disconnected")
