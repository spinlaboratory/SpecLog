import logging
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from SpecLog.logger import SpecLog, debugLog
from SpecLog.logger import debug as debug_log_module


class SpecLogTests(unittest.TestCase):
    def test_failed_string_conversion_returns_nan(self):
        logger = SpecLog.__new__(SpecLog)
        logger.debugLogger = Mock(spec=logging.Logger)

        self.assertEqual(logger._returnStringConverter("", ",", 2), "nan")


class DebugLogTests(unittest.TestCase):
    def test_reconfiguration_does_not_accumulate_handlers(self):
        fake_config = SimpleNamespace(
            settings={"log_folder_location": "unused"}
        )

        def handler(*args, **kwargs):
            return Mock(spec=logging.Handler)

        with (
            patch.object(debug_log_module, "loggerConfig", return_value=fake_config),
            patch.object(debug_log_module.os.path, "exists", return_value=True),
            patch.object(debug_log_module.logging, "FileHandler", side_effect=handler),
            patch.object(debug_log_module.logging, "StreamHandler", side_effect=handler),
        ):
            first = debugLog("config.cfg").logger
            second = debugLog("config.cfg").logger
            owned_handlers = [
                handler
                for handler in second.handlers
                if getattr(handler, "_speclog_handler", False)
            ]

            self.assertIs(first, second)
            self.assertEqual(len(owned_handlers), 2)

            for handler in list(second.handlers):
                if getattr(handler, "_speclog_handler", False):
                    second.removeHandler(handler)
                    handler.close()
