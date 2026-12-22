import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from SpecLog.SpecMonitor import _build_parser
from SpecLog.SpecLogger import (
    _build_parser as build_logger_parser,
    configure_startup,
    control_scheduled_logger,
    main_func as logger_main,
)


class SpecMonitorCliTests(unittest.TestCase):
    def test_monitor_debug_flag_matches_logger_syntax(self):
        args = _build_parser().parse_args(["-debug", "True"])
        self.assertEqual(args.debug, "True")
        self.assertEqual(args.number_of_file, 10)

    def test_monitor_retains_optional_file_count(self):
        args = _build_parser().parse_args(["25", "-debug", "False"])
        self.assertEqual(args.debug, "False")
        self.assertEqual(args.number_of_file, 25)


class SpecLoggerCliTests(unittest.TestCase):
    def test_config_flag_opens_editor_mode_without_logger_status(self):
        args = build_logger_parser().parse_args(["--config"])
        self.assertTrue(args.config)
        self.assertIsNone(args.status)

    def test_startup_true_creates_system_start_task(self):
        runner = Mock(return_value=SimpleNamespace(returncode=0, stdout="", stderr=""))
        with patch("SpecLog.SpecLogger.os.path.isfile", return_value=True):
            message = configure_startup(True, "C:/SpecLog/runner.exe", runner)

        command = runner.call_args.args[0]
        self.assertTrue(command[0].lower().endswith("schtasks.exe"))
        self.assertIn("/Create", command)
        self.assertIn("ONSTART", command)
        self.assertIn("SYSTEM", command)
        self.assertIn("0000:30", command)
        self.assertIn("without login", message)

    def test_startup_false_disables_existing_task(self):
        result = SimpleNamespace(returncode=0, stdout="", stderr="")
        runner = Mock(side_effect=[result, result])

        message = configure_startup(False, runner=runner)

        self.assertIn("/Query", runner.call_args_list[0].args[0])
        self.assertIn("/DISABLE", runner.call_args_list[1].args[0])
        self.assertIn("disabled", message)

    def test_start_uses_scheduled_task_when_installed(self):
        result = SimpleNamespace(returncode=0, stdout="", stderr="")
        runner = Mock(side_effect=[result, result])

        message = control_scheduled_logger("start", runner)

        self.assertIn("/Query", runner.call_args_list[0].args[0])
        self.assertIn("/Run", runner.call_args_list[1].args[0])
        self.assertIn("start requested", message)

    def test_stop_uses_scheduled_task_when_installed(self):
        result = SimpleNamespace(returncode=0, stdout="", stderr="")
        runner = Mock(side_effect=[result, result])

        message = control_scheduled_logger("stop", runner)

        self.assertIn("/End", runner.call_args_list[1].args[0])
        self.assertIn("stopped", message)

    def test_process_control_fails_when_task_is_missing(self):
        missing = SimpleNamespace(returncode=1, stdout="", stderr="")
        runner = Mock(return_value=missing)

        with self.assertRaisesRegex(RuntimeError, "scheduled task"):
            control_scheduled_logger("start", runner)
        self.assertEqual(runner.call_count, 1)

    def test_default_command_only_requests_scheduled_task(self):
        with (
            patch(
                "SpecLog.SpecLogger.control_scheduled_logger",
                return_value="SpecLogger scheduled task start requested.",
            ) as control,
            patch("SpecLog.SpecLogger.subprocess.Popen") as popen,
        ):
            result = logger_main([])

        self.assertEqual(result, 0)
        control.assert_called_once_with("start")
        popen.assert_not_called()
