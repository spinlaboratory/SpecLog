"""Background data acquisition process for SpecLogger."""

import os
import ctypes
import multiprocessing
import signal
import time
from pathlib import Path

from ..config.settings import loggerConfig
from .control import control_files
from .service import run_worker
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


def supervise(config_file, stop, logger, worker=run_worker):
    """Restart abnormal worker exits, backing off during repeated failures."""
    context = multiprocessing.get_context("spawn")
    delay = 1
    with control_files(Path(config_file).parent) as (marker, request):
        while not stop.is_set():
            started = time.monotonic()
            process = context.Process(target=worker, args=(config_file, stop))
            process.start()
            try:
                while process.is_alive():
                    marker.touch()
                    if request.exists():
                        stop.set()
                    process.join(.5)
                code = process.exitcode
            finally:
                if process.is_alive():
                    stop.set()
                    process.join()
                process.close()
            if stop.is_set() or code == 0:
                break
            if time.monotonic() - started >= 60:
                delay = 1
            logger.error("Worker exited with code %s. Restart in %s seconds", code, delay)
            for _ in range(delay):
                marker.touch()
                if request.exists() or stop.wait(1):
                    return
            delay = min(60, delay * 2)


def main_func(config_file=None):
    if _another_logger_is_running():
        return
    config = loggerConfig(config_file)
    logger = debugLog(config_file, parsed=config).logger
    stop = multiprocessing.get_context("spawn").Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    supervise(config.config_file, stop, logger)


if __name__ == "__main__":
    main_func()
