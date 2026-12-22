import unittest
from configparser import ConfigParser
from types import SimpleNamespace

from SpecLog.config import loggerConfig
from SpecLog.config.editor import ConfigEditor


class LoggerConfigTests(unittest.TestCase):
    def test_command_literals_are_safe_and_lists_keep_their_commas(self):
        config = loggerConfig.__new__(loggerConfig)
        parsed = config._command_analysis(
            "READ?, min = 0, indicators = ['ok', '*fault']"
        )

        self.assertEqual(parsed["min"], 0)
        self.assertEqual(parsed["indicators"], ["ok", "fault"])
        self.assertEqual(parsed["indicators_reverse"], [False, True])

        with self.assertRaises((ValueError, SyntaxError)):
            config._command_analysis(
                "READ?, min = __import__('os').getcwd()"
            )

    def test_invalid_termination_raises_value_error(self):
        config = loggerConfig.__new__(loggerConfig)
        with self.assertRaises(ValueError):
            config._getTermination("invalid")


class ConfigEditorTests(unittest.TestCase):
    def test_required_settings_validation(self):
        config = ConfigParser()
        config.read_dict(
            {
                "SETTINGS": {
                    "log_interval": "10",
                    "log_folder_location": "C:/Users/Public/",
                    "save_file_size_kb": "1024",
                }
            }
        )
        editor = SimpleNamespace(config=config)
        ConfigEditor._validate_structure(editor)

        config.remove_option("SETTINGS", "log_interval")
        with self.assertRaises(ValueError):
            ConfigEditor._validate_structure(editor)

    def test_task_without_enabled_element_defaults_to_enabled(self):
        task_xml = b"""<?xml version="1.0" encoding="UTF-8"?>
        <Task xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
          <Settings><StartWhenAvailable>true</StartWhenAvailable></Settings>
        </Task>"""

        self.assertTrue(ConfigEditor._parse_task_enabled(task_xml))

    def test_task_enabled_element_is_namespace_agnostic(self):
        task_xml = b"""<Task xmlns="urn:test">
          <Settings><Enabled>false</Enabled></Settings>
        </Task>"""

        self.assertFalse(ConfigEditor._parse_task_enabled(task_xml))
