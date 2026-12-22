"""Cooperative worker lifetime and configuration changes between samples."""

from pathlib import Path
import multiprocessing
import signal
import time

from ..config.settings import loggerConfig
from .core import SpecLog


def revision(path):
    try:
        stat = Path(path).stat()
        return stat.st_mtime_ns, stat.st_size
    except OSError:
        return None


def validate_runtime(config):
    for device in config.devices.values():
        if device["device_status"] and device["protocol"].lower() in ("serial", "usb"):
            if not device["address"] or not device["termination"]:
                raise ValueError("Serial devices require an address and terminator")
            if device["parity"] not in (None, 0, 1, 2, 3, 4) or device["stop_bits"] not in (None, 10, 15, 20):
                raise ValueError("Invalid serial parity or stop bits")
        if device["protocol"].lower() not in {"serial", "usb", "simulated", "ethernet"}:
            raise ValueError(f"Unsupported transport {device['protocol']}")
    if int(config.settings["limit_hours"]) < 0:
        raise ValueError("limit_hours cannot be negative")


def reload_logger(log):
    """Validate before releasing exclusive COM handles. Restore on setup failure."""
    try:
        candidate = loggerConfig(log.config.config_file)
        validate_runtime(candidate)
    except Exception:
        log.debugLogger.exception("Ignoring invalid configuration update")
        return log
    previous = log.config
    log.close()
    try:
        return SpecLog(candidate.config_file, parsed=candidate)
    except Exception:
        log.debugLogger.exception("Configuration rejected, restoring previous settings")
        return SpecLog(previous.config_file, parsed=previous)


def run_worker(config_file, stop):
    def request_stop(*_):
        stop.set()

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, request_stop)
    parent = multiprocessing.parent_process()
    version = revision(config_file)
    log = SpecLog(config_file)
    log.debugLogger.info("SpecLog logging started")
    try:
        while not stop.is_set() and (parent is None or parent.is_alive()):
            current = revision(config_file)
            if current and current != version:
                version = current
                log = reload_logger(log)
            log.log()
            # Preserve phase across wakeups while allowing a quick stop or reload.
            remaining = log.scheduler.deadline - time.monotonic()
            if remaining < 0:
                log.scheduler.skip_expired()
                remaining = log.scheduler.deadline - time.monotonic()
            stop.wait(max(0, min(1, remaining)))
    except Exception:
        log.debugLogger.exception("Logger worker failed")
        raise
    finally:
        log.close()
