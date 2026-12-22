from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import socket
import tempfile
import unittest
from unittest.mock import Mock, patch

from SpecLog.config import loggerConfig
from SpecLog.device import EthernetProtocol
from SpecLog.device.protocols.ethernet import EthernetConnection
from SpecLog.logger import SpecLog
from SpecLog.logger.service import validate_runtime


class EthernetTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.cfg = Path(folder.name) / "test.cfg"
        self.template = f"""[SETTINGS]
log_interval = 1
log_folder_location = {folder.name}
limit_hours = 24
save_file_size_kb = 0
backup_copies = 0

[Probe]
protocol = Ethernet
device_status = True
driver = lakeshore218
address = 127.0.0.1
port = 5025
timeout = 2
temperature = channel = 2
"""

    def test_tcp_acquisition_disconnect_and_reconnect(self):
        def serve(listener):
            requests = []
            for value in (b"4.2\r\n", b"4.5\r\n"):
                stream, _ = listener.accept()
                with stream:
                    stream.settimeout(4)
                    with stream.makefile("rb") as source:
                        requests.append(source.readline())
                        stream.sendall(b"SIM,218\r\n")
                        requests.append(source.readline())
                        stream.sendall(value)
                        if value == b"4.2\r\n":
                            requests.append(source.readline())
                            stream.sendall(b"partial")
            return requests

        with socket.socket() as listener, ThreadPoolExecutor(max_workers=1) as pool:
            listener.bind(("127.0.0.1", 0))
            listener.listen()
            listener.settimeout(5)
            port = listener.getsockname()[1]
            self.cfg.write_text(self.template.replace("5025", str(port)))
            server = pool.submit(serve, listener)
            with patch("SpecLog.logger.core.debugLog"):
                log = SpecLog(str(self.cfg))
            try:
                validate_runtime(log.config)
                self.assertEqual(log.log().readings[0].value, 4.2)
                log.scheduler.deadline = None
                self.assertEqual(log.log().readings[0].quality.value, "disconnected")
                device = log.devices.devices["Probe"]
                self.assertEqual(device.info.state, "retry_wait")
                self.assertIsNone(device.info.device)
                device.info.next_retry_time = 0
                log.scheduler.deadline = None
                self.assertEqual(log.log().readings[0].value, 4.5)
                self.assertEqual(server.result(timeout=5), [
                    b"*IDN?\r\n", b"KRDG?2\r\n", b"KRDG?2\r\n", b"*IDN?\r\n", b"KRDG?2\r\n"
                ])
                address, = log.storage.db.execute("SELECT address FROM devices").fetchone()
                self.assertEqual(address, f"127.0.0.1:{port}")
            finally:
                log.close()

    def test_frames_can_span_reads_or_share_a_packet(self):
        stream = Mock()
        stream.recv.side_effect = [b"1\r", b"\n2\r\n"]
        connection = EthernetConnection(stream, 1)
        protocol = EthernetProtocol()
        self.assertEqual(protocol.query(connection, "MEAS?", "\r\n"), "1\r\n")
        self.assertEqual(protocol.query(connection, "NEXT?", "\r\n"), "2\r\n")
        self.assertEqual(stream.recv.call_count, 2)

    def test_timeout_applies_to_whole_reply(self):
        stream = Mock()
        stream.recv.return_value = b"partial"
        with patch("SpecLog.device.protocols.ethernet.time.monotonic", side_effect=[0, .2, 1.1]):
            with self.assertRaises(TimeoutError):
                EthernetProtocol().query(EthernetConnection(stream, 1), "Q", "\n")
        stream.recv.assert_called_once()

    def test_settings_validation_and_alias(self):
        self.cfg.write_text(self.template.replace("address = 127.0.0.1", "ip_address = ::1"))
        config = loggerConfig(str(self.cfg))
        self.assertEqual(config.devices["Probe"]["address"], "::1")
        self.assertEqual(config.devices["Probe"]["port"], 5025)
        self.assertEqual(list(config.commands["Probe"]), ["temperature"])
        for old, new in (("127.0.0.1", "not-an-ip"), ("5025", "65536"),
                         ("5025", "0"), ("5025", "3.5"), ("port = 5025", ""),
                         ("timeout = 2", "timeout = nan"), ("timeout = 2", "timeout = 0")):
            with self.subTest(setting=new):
                self.cfg.write_text(self.template.replace(old, new))
                with self.assertRaisesRegex(ValueError, "Probe"):
                    loggerConfig(str(self.cfg))

    def test_disabled_ethernet_does_not_open_or_scan(self):
        self.cfg.write_text(self.template.replace("device_status = True", "device_status = False"))
        with patch("socket.create_connection") as connect, patch("SpecLog.logger.core.debugLog"):
            log = SpecLog(str(self.cfg))
            try:
                self.assertEqual(log.log().readings[0].quality.value, "disabled")
                connect.assert_not_called()
            finally:
                log.close()
