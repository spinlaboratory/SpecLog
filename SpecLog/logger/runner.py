"""Background data acquisition process for SpecLogger."""

import os
import ctypes
import sqlite3

from .core import SpecLog
from .debug import debugLog
from .status import LOGGER_MUTEX_NAME

_logger_mutex = None


def _another_logger_is_running():
    global _logger_mutex
    if os.name != "nt":
        return False
    _logger_mutex = ctypes.windll.kernel32.CreateMutexW(
        None, False, LOGGER_MUTEX_NAME
    )
    return ctypes.windll.kernel32.GetLastError() == 183


def popout(level=0):
    if level == 0:
        return
    elif level == 1:
        ctypes.windll.user32.MessageBoxW(0, 'Warning: System is reaching the limit', "Logger", 1)
    elif level > 2:
        ctypes.windll.user32.MessageBoxW(0, 'Warning: System is error', "Logger", 1)


def main_func(config_file=None):
    logger = debugLog(config_file).logger
    if _another_logger_is_running():
        logger.warning("SpecLogger is already running in the background")
        return

    try:
        log = SpecLog(config_file)
    except Exception:
        logger.exception("SpecLog initialization failed")
        return

    logger.info("SpecLog logging started")
    try:
        while True:
            try:
                log.log()
            except sqlite3.Error:
                logger.exception("Database write failed; sample lost, retrying next interval")
            log.scheduler.wait()
    except Exception:
        logger.critical("Logging failed", exc_info=True)
    finally:
        log.close()


if __name__ == "__main__":
    main_func()
