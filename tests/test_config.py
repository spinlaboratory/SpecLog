import unittest
from configparser import ConfigParser
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import QEvent

from SpecLog.config import loggerConfig
from SpecLog.config.editor import ConfigEditor
from SpecLog.device.drivers import F70Driver


class DriverConfigTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.cfg"
        example = Path(__file__).parents[1] / "SpecLog/config/config.cfg"
        self.path.write_text(example.read_text())

    def test_bundled_measurements_and_wire_defaults(self):
        config = loggerConfig(str(self.path))
        f70 = config.devices["F70"]
        driver = F70Driver()
        self.assertEqual(driver.command(f70["id_command"]), "$ID1D629")
        self.assertEqual((f70["termination"], f70["delimiter"], f70["index"]), ("\r", ",", 1))
        self.assertEqual(
            [driver.command(info["command"]) for info in config.commands["F70"].values()],
            ["$TE140B8", "$TE241F8", "$TE38139", "$PR171F6", "$STA3504"],
        )
        status = config.commands["F70"]["status"]
        self.assertEqual((status["bits"], status["bit_static"]), (9, "301"))
        self.assertEqual(status["indicators_reverse"], [False] + [True] * 7 + [False])
        lake = config.devices["MODEL218E"]
        self.assertEqual((lake["termination"], lake["data_bits"], lake["parity"]), ("\r\n", 7, 1))
        self.assertEqual(config.commands["MODEL218E"]["2nd_stage"]["command"], "KRDG?2")
        self.assertEqual(config.commands["MODEL218E"]["2nd_stage"]["unit"], "K")

    def test_overrides_and_raw_commands(self):
        self.path.write_text(self.path.read_text() + """
[Custom]
driver = F70
termination = LF
baud_rate = 19200
status = disabled
pressure = $PR171F6, alias = Raw

[Other]
temperature = READ?, alias = Temp

[Cold]
driver = lakeshore218
probe = channel=8, alias = Probe, max = 5
""")
        config = loggerConfig(str(self.path))
        self.assertEqual(config.devices["Custom"]["termination"], "\n")
        self.assertEqual(config.devices["Custom"]["baud_rate"], 19200)
        self.assertNotIn("status", config.commands["Custom"])
        self.assertEqual(config.commands["Custom"]["pressure"]["command"], "$PR171F6")
        self.assertEqual(config.commands["Other"]["temperature"]["command"], "READ?")
        self.assertEqual(config.commands["Cold"]["probe"]["command"], "KRDG?8")

    def test_invalid_selectors_fail_with_section_and_variable(self):
        original = self.path.read_text()
        for bad in ("channel = 0", "channel = 9", "channel = 1.2", "channel = X"):
            with self.subTest(bad=bad):
                self.path.write_text(original.replace("channel = 1", bad))
                with self.assertRaisesRegex(ValueError, r"MODEL218E.*1st_stage"):
                    loggerConfig(str(self.path))
        self.path.write_text(original.replace("compressor_pressure", "typo"))
        with self.assertRaisesRegex(ValueError, "F70.*typo"):
            loggerConfig(str(self.path))

    def test_editor_round_trip_and_indicator_override(self):
        app = QApplication.instance() or QApplication([])
        with patch.object(ConfigEditor, "_refresh_logger_status"), patch.object(
            ConfigEditor, "_refresh_startup_status"
        ):
            editor = ConfigEditor(self.path)
            try:
                editor.change_section("F70")
                table = editor.bit_command_table
                self.assertEqual(len(editor._indicator_data(table, 0)), 9)
                editor.change_section("MODEL218E")
                self.assertEqual(editor.config["F70"]["status"], "enabled, alias = Status")
                editor.change_section("F70")
                self.assertTrue(editor.config["MODEL218E"]["1st_stage"].startswith("channel = 1,"))
                items = editor._indicator_data(table, 0)
                items[0]["name"] = "Running"
                editor._set_indicator_button(table, 0, items)
                editor._commit_current_section()
                with self.path.open("w") as stream:
                    editor.config.write(stream)
                config = loggerConfig(str(self.path))
                self.assertEqual(config.commands["F70"]["status"]["indicators"][0], "Running")
            finally:
                editor.close()
                editor.deleteLater()
                app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
                app.processEvents()

    def test_editor_ethernet_settings_round_trip(self):
        app = QApplication.instance() or QApplication([])
        with patch.object(ConfigEditor, "_refresh_logger_status"), patch.object(
            ConfigEditor, "_refresh_startup_status"
        ):
            editor = ConfigEditor(self.path)
            try:
                editor.change_section("MODEL218E")
                editor.ethernet_button.click()
                editor.table.setFocus()
                rows = {editor.table.item(row, 0).text(): row for row in range(editor.table.rowCount())}
                editor.table.item(rows["address"], 1).setText("192.0.2.10")
                editor.table.item(rows["port"], 1).setText("5025")
                editor.change_section("F70")
                editor.change_section("MODEL218E")
                self.assertEqual(editor.value_command_table.rowCount(), 5)
                with self.path.open("w") as stream:
                    editor.config.write(stream)
                device = loggerConfig(str(self.path)).devices["MODEL218E"]
                self.assertEqual((device["protocol"], device["address"], device["port"]),
                                 ("ethernet", "192.0.2.10", 5025))
            finally:
                editor.close()
                editor.deleteLater()
                app.sendPostedEvents(None, QEvent.Type.DeferredDelete)

    def test_measurement_selectors_save_and_preserve_legacy_queries(self):
        app = QApplication.instance() or QApplication([])
        extra = """
[Generic]
pressure = READ?, alias = Pressure
"""
        self.path.write_text(self.path.read_text() + extra)
        with patch.object(ConfigEditor, "_refresh_logger_status"), patch.object(
            ConfigEditor, "_refresh_startup_status"
        ):
            editor = ConfigEditor(self.path)
            try:
                editor.change_section("F70")
                editor.value_tabs.setCurrentIndex(1)
                self.assertEqual(editor.value_tabs.tabText(1), "Measurements")
                table = editor.value_command_table
                self.assertFalse(table.isColumnHidden(1))
                table.cellWidget(0, 1).setCurrentText("Disabled")
                editor.change_section("MODEL218E")
                self.assertFalse(editor.command_type_tabs.isTabVisible(1))
                self.assertEqual(table.cellWidget(0, 1).currentText(), "1")
                table.cellWidget(0, 1).setCurrentText("8")
                editor.change_section("Generic")
                self.assertIsNone(table.cellWidget(0, 1))
                self.assertEqual(table.item(0, 1).text(), "READ?")
                editor.save_config()
                parsed = loggerConfig(str(self.path))
                self.assertNotIn("helium_discharge_temperature", parsed.commands["F70"])
                self.assertEqual(parsed.commands["MODEL218E"]["1st_stage"]["command"], "KRDG?8")

                # Public files from previous versions have no driver setting.
                self.path.write_text(self.path.read_text().split("[F70]")[0] +
                                     "[F70]\ncompressor_pressure = $PR171F6\n"
                                     "[MODEL218E]\nprobe = KRDG?3\n")
                editor.load_config()
                editor.change_section("F70")
                self.assertTrue(table.isColumnHidden(1))
                editor.change_section("MODEL218E")
                self.assertFalse(table.isColumnHidden(1))
                self.assertEqual(table.cellWidget(0, 1).currentText(), "3")
                table.cellWidget(0, 1).setCurrentText("7")
                editor._commit_current_section()
                self.assertEqual(editor.config["F70"]["compressor_pressure"], "$PR171F6")
                self.assertEqual(editor.config["MODEL218E"]["probe"], "KRDG?7")
            finally:
                editor.close()
                editor.deleteLater()
                app.sendPostedEvents(None, QEvent.Type.DeferredDelete)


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
