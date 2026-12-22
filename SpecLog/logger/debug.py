"""
This is debug log class for logger

Author: Yen-Chun Huang

Company: Bruker BioSpin
"""

import logging
from ..config.settings import loggerConfig
import os


class debugLog:
    def __init__(self, config_file: str = None, *, parsed=None):
        config = parsed or loggerConfig(config_file)
        settings = config.settings
        log_dir = settings["log_folder_location"] + "/LOG/"

        if not os.path.exists(log_dir):
            os.makedirs(log_dir, exist_ok=True)

        logpath = log_dir + "/debug_log.txt"
        self.logger = logging.getLogger(__name__)
        self.logger.setLevel(logging.DEBUG)
        self.logger.propagate = False

        # Reconfiguration should replace this class's handlers rather than
        # multiplying every subsequent log message.
        close_handlers()

        ch = logging.FileHandler(str(logpath))
        ch._speclog_handler = True
        ch.setLevel(logging.INFO)
        ch2 = logging.StreamHandler()
        ch2._speclog_handler = True
        ch2.setLevel(logging.DEBUG)
        formatter = logging.Formatter(
            "%(asctime)s - [%(filename)s:%(lineno)d] - %(levelname)s - %(message)s"
        )
        ch.setFormatter(formatter)
        ch2.setFormatter(formatter)
        self.logger.addHandler(ch)
        self.logger.addHandler(ch2)


def close_handlers():
    """Release package-owned handlers before reconfiguration or demo cleanup."""
    logger = logging.getLogger(__name__)
    for handler in list(logger.handlers):
        if getattr(handler, "_speclog_handler", False):
            logger.removeHandler(handler)
            handler.close()
