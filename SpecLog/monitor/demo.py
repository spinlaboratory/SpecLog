"""Isolated simulation. Only the packaged example devices are used."""

from configparser import ConfigParser
from pathlib import Path

SCENARIOS = ("normal", "ramp", "timeout", "disconnect", "recover", "invalid", "fault")


def demo_config(directory, scenario):
    config = ConfigParser()
    config.read(Path(__file__).parents[1] / "config" / "config.cfg")
    config["SETTINGS"].update(log_folder_location=str(directory), log_interval="1",
                              backup_copies="0", retention_days="0")
    for name, driver in (("F70", "f70"), ("MODEL218E", "lakeshore218")):
        config[name].update(driver=driver, protocol="simulated", address="SIM",
                            simulation=scenario if name == "F70" else "normal")
    for name in ("1st_stage", "2nd_stage", "magnet_lhs", "magnet_rhs", "magnet_switch"):
        config["MODEL218E"][name] += ", unit = K"
    path = Path(directory) / "simulation.cfg"
    with path.open("w") as stream:
        config.write(stream)
    return str(path)
