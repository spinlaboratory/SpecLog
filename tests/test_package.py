"""Check installed launch targets and imports used by older clients."""

from importlib import import_module
import unittest

from SpecLog.monitor.style import load_monitor_style


class PackageTests(unittest.TestCase):
    def test_legacy_imports_resolve_to_the_same_modules(self):
        names = {
            "SpecLog": "logger.core",
            "debugLog": "logger.debug",
            "loggerConfig": "config.settings",
            "config_editor": "config.editor",
            "startup_task": "logger.startup",
            "logger_status": "logger.status",
            "monitor_style": "monitor.style",
            "history": "monitor.history",
            "run_logger": "logger.runner",
            "run_monitor": "monitor.runner",
        }
        for old, new in names.items():
            with self.subTest(module=old):
                self.assertIs(
                    import_module(f"SpecLog.{old}"), import_module(f"SpecLog.{new}")
                )

    def test_monitor_style_is_available(self):
        self.assertTrue(load_monitor_style())
