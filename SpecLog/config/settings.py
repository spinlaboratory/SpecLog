"""
This is configuration file for logger

The class has name: 'loggerConfig'. It has one following functions:

Read a configuration file to create settings dictionary, devices dictionary and command dictionary

Logger will use the three dictionaries.

Author: Yen-Chun Huang

Company: Bruker BioSpin
"""

import ast
import logging
import os
from ..device.drivers import DRIVERS
from ..device.protocols import EthernetProtocol
from ..alarms.rules import validate
from .config import (
    CONFIG,
    _get_log_config,
)
from configparser import ConfigParser

device_default = {
    "device_status": False,
    "protocol": "serial",
    "driver": "generic",
    "simulation": "normal",
    "address": None,
    "id_command": "*IDN?",
    "baud_rate": 9600,
    "termination": "\n",
    "data_bits": 8,
    "flow_control": None,
    "parity": None,
    "stop_bits": None,
    "delimiter": "",
    "index": 0,
}

# command format in config file: variable: command, alias, min, max, static
command_default = {
    "command": None,
    "alias": None,
    "unit": None,
    "min": None,
    "max": None,
    "static": None,
    "bits": None,
    "bit_static": None,
    "indicators": None,
    "indicators_reverse": None
}


def communication_defaults(protocol):
    """Keep Ethernet-only keys available as measurement names on other transports."""
    if protocol.lower() == "ethernet":
        return {**device_default, **EthernetProtocol.defaults}
    return device_default


class loggerConfig:
    def __init__(self, config_file: str = None):
        """
        config_dir (str): the directory to the config file

        """
        self.config, self.config_file = self._getConfig(config_file)

        self.settings = self._getSettings()
        self.devices = self._getDevices()
        self.commands = self._getCommands()
        for name, device in self.devices.items():
            driver = device["driver"]
            if device["simulation"] not in {"normal", "timeout", "disconnect", "recover", "ramp", "fault", "invalid"}:
                raise ValueError(f"Unknown simulation for {name}")
            if device["device_status"]:
                parser = DRIVERS[driver]()
                parser.command(device["id_command"])
                for info in self.commands[name].values():
                    parser.command(info["command"])

    def _getConfig(self, config_file):
        if config_file:
            config_dir = os.path.dirname(config_file)  # get directory
            config_name = os.path.basename(config_file)  # get file name

        else:
            # default directory and file name
            config_dir = CONFIG["SETTINGS"]["log_folder_location"] + "/LOG_Config/"
            config_name = "config.cfg"
            config_file = config_dir + config_name
            _get_log_config(config_name, key="public")

        config = ConfigParser()
        config.read(config_file)
        return config, config_file

    def _getSettings(self):
        """ """
        settings = {}
        for key, value in self.config["SETTINGS"].items():
            if value.isdigit() or value in ["True", "False", "None"]:
                settings[key] = ast.literal_eval(value)
            else:
                settings[key] = value
        export = str(settings.get("csv_export", True)).lower()
        if export not in {"true", "false", "1", "0", "yes", "no"}:
            raise ValueError("csv_export must be True or False")
        settings["csv_export"] = export in {"true", "1", "yes"}
        if int(settings["log_interval"]) < 1:
            raise ValueError("log_interval must be at least one second")
        if int(settings["save_file_size_kb"]) < 0:
            raise ValueError("save_file_size_kb cannot be negative")
        for key, default in (("backup_copies", 7), ("disk_warning_mb", 1024), ("retention_days", 0)):
            settings[key] = int(settings.get(key, default))
            if settings[key] < 0:
                raise ValueError(f"{key} cannot be negative")
        if settings["retention_days"] and not settings["backup_copies"]:
            raise ValueError("Retention requires verified backups")
        return settings

    def _getDevices(self):
        devices = {}
        for section in self.config.sections():
            if section == "SETTINGS":
                continue
            options = self.config[section]
            driver = options.get("driver", "generic").lower()
            if driver not in DRIVERS:
                raise ValueError(f"Unknown driver {driver} for {section}")
            protocol = options.get("protocol", "serial").lower()
            defaults = communication_defaults(protocol)
            settings = {**defaults, **DRIVERS[driver].defaults, "driver": driver}
            for key in defaults:
                if key not in options or key == "driver":
                    continue
                value = options[key]
                if key in {"device_status", "baud_rate", "flow_control", "parity",
                           "stop_bits", "data_bits", "index"}:
                    value = ast.literal_eval(value)
                elif key == "termination":
                    value = self._getTermination(value)
                settings[key] = value
            if protocol == "ethernet":
                settings["address"] = settings["address"] or settings["ip_address"]
                if settings["device_status"]:
                    try:
                        host, port, timeout = EthernetProtocol.endpoint(settings)
                    except ValueError as error:
                        raise ValueError(f"[{section}] {error}") from error
                    settings.update(address=host, ip_address=host, port=port, timeout=timeout)
            devices[section] = settings
        return devices

    def _getCommands(self):
        commands = {}
        for section, settings in self.devices.items():
            driver = DRIVERS[settings["driver"]]
            commands[section] = {}
            for key, value in self.config[section].items():
                if key in settings:
                    continue
                try:
                    info = self._command_analysis(value, key, driver)
                except ValueError as error:
                    raise ValueError(f"[{section}] {key}: {error}") from error
                if info is not None:
                    commands[section][key] = info
        return commands

    def _command_analysis(self, command_string, name="", driver=None):
        """Resolve the first field through the driver, then apply user options."""
        selector, *options = self._split_command_items(command_string)
        defaults = (driver or DRIVERS["generic"]).measurement(name, selector)
        if defaults is None:
            return None
        command_info = {**command_default, **defaults}
        for item in options:
            key, value = (part.strip() for part in item.split("=", 1))
            if key in {"alias", "unit", "bit_static"}:
                command_info[key] = value
            else:
                command_info[key] = ast.literal_eval(value)

        if command_info['indicators']:
            command_info['indicators_reverse'] = [False] * len(command_info['indicators'])
            for i in range(len(command_info['indicators'])):
                if '*' in command_info['indicators'][i]:
                    command_info['indicators_reverse'][i] = True
                    command_info['indicators'][i] = command_info['indicators'][i].replace('*', '')

        validate(command_info)
        return command_info

    @staticmethod
    def _split_command_items(command_string: str):
        """Split command options without splitting lists or quoted strings."""
        items = []
        start = 0
        depth = 0
        quote = None
        escaped = False

        for index, character in enumerate(command_string):
            if escaped:
                escaped = False
                continue
            if character == "\\" and quote:
                escaped = True
                continue
            if quote:
                if character == quote:
                    quote = None
                continue
            if character in {"'", '"'}:
                quote = character
            elif character in "[({":
                depth += 1
            elif character in "]) }".replace(" ", ""):
                depth = max(0, depth - 1)
            elif character == "," and depth == 0:
                items.append(command_string[start:index].strip())
                start = index + 1

        items.append(command_string[start:].strip())
        return items

    def _getTermination(self, termination: str):
        """
        Return CR or Lf in string

        Args:
            termination (str): CR, LF, CRLF or LFCR

        Return:
            termination (str): termination in string with backslash
        """

        if termination.replace("LF", "").replace("CR", ""):
            logging.getLogger(__name__).error("Termination is not valid")
            raise ValueError("Termination is not valid")
        eval_termination = termination.replace("LF", "\n").replace("CR", "\r")

        return eval_termination


if __name__ == "__main__":
    config = loggerConfig()
