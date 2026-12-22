import unittest
from unittest.mock import Mock

from SpecLog.acquisition.scheduler import FixedRateScheduler
from SpecLog.acquisition.validator import MeasurementProcessor
from SpecLog.device.protocols.serial import SerialProtocol


class SchedulerTests(unittest.TestCase):
    def test_deadlines_survive_slow_acquisition_and_late_wake(self):
        now = [100.0]

        def advance(seconds):
            now[0] += seconds

        scheduler = FixedRateScheduler(10, Mock(), clock=lambda: now[0], sleep=advance)
        self.assertTrue(scheduler.due())
        advance(2)
        self.assertFalse(scheduler.due())
        scheduler.wait()
        self.assertEqual(now[0], 110)
        self.assertTrue(scheduler.due())
        advance(23)
        scheduler.wait()
        self.assertEqual(now[0], 140)
        self.assertEqual(scheduler.missed, 2)
        advance(21)
        self.assertTrue(scheduler.due())
        self.assertFalse(scheduler.due())
        self.assertEqual(scheduler.missed, 4)
        self.assertEqual(scheduler.deadline, 170)

    def test_interval_must_be_positive(self):
        with self.assertRaises(ValueError):
            FixedRateScheduler(0, Mock())

    def test_serial_requires_complete_frames(self):
        serial = SerialProtocol.__new__(SerialProtocol)
        port = Mock()
        for frame in (b"", b"123", b"123\r"):
            port.read_until.return_value = frame
            with self.assertRaises(TimeoutError):
                serial.query(port, "READ?", "\r\n")
        port.read_until.return_value = b"123\r\n"
        self.assertEqual(serial.query(port, "READ?", "\r\n"), "123\r\n")

    def test_bad_fields_and_bit_status(self):
        processor = MeasurementProcessor()
        settings = {"delimiter": ",", "index": 1}
        for text in ("ERR", "x,", "x,nan", "x,Inf", "x,1 2"):
            result = processor.process("a", "t", text, settings, {})
            self.assertIsNone(result.value)
            self.assertEqual(result.quality.value, "invalid_response")
        result = processor.process("a", "s", "x,12C\r", settings,
                                   {"bits": 9, "bit_static": "12C"})
        self.assertEqual((result.value, result.text, result.warning), (300, "12C", 0))
