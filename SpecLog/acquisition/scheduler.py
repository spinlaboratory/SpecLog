"""Fixed-rate sampling on the monotonic clock."""

import math
import time


class FixedRateScheduler:
    def __init__(self, interval, logger, *, clock=time.monotonic, sleep=time.sleep):
        if not math.isfinite(interval) or interval <= 0:
            raise ValueError("log_interval must be positive and finite")
        self.interval = interval
        self.logger = logger
        self.clock = clock
        self.sleep = sleep
        self.missed = 0
        self.deadline = None

    def due(self):
        """Claim the most recent due tick without replaying older ticks."""
        now = self.clock()
        if self.deadline is None:
            self.deadline = now
        if now < self.deadline:
            return False
        skipped = int((now - self.deadline) // self.interval)
        self._advance(skipped)
        self.deadline += self.interval
        return True

    def _advance(self, skipped):
        if skipped:
            self.deadline += skipped * self.interval
            self.missed += skipped
            self.logger.warning("Skipped %d sampling interval(s)", skipped)

    def skip_expired(self):
        """After acquisition, skip expired deadlines and wait for the next slot."""
        remaining = self.deadline - self.clock()
        if remaining < 0:
            self._advance(math.ceil(-remaining / self.interval))

    def wait(self):
        self.skip_expired()
        while (remaining := self.deadline - self.clock()) > 0:
            self.sleep(remaining)
