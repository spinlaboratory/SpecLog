"""Isolated simulation. Only the packaged example devices are used."""

from configparser import ConfigParser
from pathlib import Path

SCENARIOS = ("normal", "ramp", "timeout", "disconnect", "recover", "invalid", "fault")


def demo_config(directory, scenario):
    config = ConfigParser()
    config.read(Path(__file__).parents[1] / "config" / "config.cfg")
    config["SETTINGS"].update(log_folder_location=str(directory), log_interval="1",
                              backup_copies="0", retention_days="0")
    for name in ("F70", "MODEL218E"):
        config[name].update(protocol="simulated", address="SIM",
                            simulation=scenario if name == "F70" else "normal")
    path = Path(directory) / "simulation.cfg"
    with path.open("w") as stream:
        config.write(stream)
    return str(path)
