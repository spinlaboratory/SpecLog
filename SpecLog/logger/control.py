"""Signal the running supervisor without abruptly ending its worker."""

from contextlib import contextmanager
from pathlib import Path
import time
import uuid

from ..config.config import PUBLIC_CONFIG_DIR


@contextmanager
def control_files(directory=PUBLIC_CONFIG_DIR):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    marker = directory / "logger.running"
    token = uuid.uuid4().hex
    request = directory / f"stop-{token}"
    marker.write_text(token, encoding="ascii")
    try:
        yield marker, request
    finally:
        request.unlink(missing_ok=True)
        if marker.exists() and marker.read_text(encoding="ascii") == token:
            marker.unlink()


def request_stop(directory=PUBLIC_CONFIG_DIR, timeout=30):
    marker = Path(directory) / "logger.running"
    if not marker.exists() or time.time() - marker.stat().st_mtime > 10:
        return False
    token = marker.read_text(encoding="ascii")
    if len(token) != 32 or not token.isalnum():
        return False
    (marker.parent / f"stop-{token}").touch()
    until = time.monotonic() + timeout
    while marker.exists():
        if time.monotonic() >= until:
            raise RuntimeError("Shutdown is still pending. Check debug_log.txt.")
        time.sleep(.1)
    return True
