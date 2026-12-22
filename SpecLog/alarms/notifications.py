"""Optional email delivery. Credentials and recipients stay outside editable configs."""

from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
import os
import smtplib
import ssl
import threading


class Notifications:
    def __init__(self, logger, enabled=True):
        self.logger = logger
        self.pool = ThreadPoolExecutor(max_workers=1) if enabled and os.getenv("SPECLOG_SMTP_HOST") else None
        self.slots = threading.BoundedSemaphore(10)

    def publish(self, events):
        for text in events:
            self.logger.info("Alarm event %s", text)
        if self.pool and events:
            if self.slots.acquire(False):
                self.pool.submit(self._send, events)
            else:
                self.logger.warning("Email queue full. Events remain in alarm history.")

    def _send(self, events):
        try:
            message = EmailMessage()
            message["From"] = os.environ["SPECLOG_SMTP_FROM"]
            message["To"] = os.environ["SPECLOG_SMTP_TO"]
            message["Subject"] = "SpecLog alarm transitions"
            message.set_content("\n".join(events))
            with smtplib.SMTP_SSL(os.environ["SPECLOG_SMTP_HOST"],
                                  int(os.getenv("SPECLOG_SMTP_PORT", "465")),
                                  timeout=10, context=ssl.create_default_context()) as smtp:
                if os.getenv("SPECLOG_SMTP_USER"):
                    smtp.login(os.environ["SPECLOG_SMTP_USER"], os.environ["SPECLOG_SMTP_PASSWORD"])
                smtp.send_message(message)
        except Exception:
            self.logger.exception("Alarm email failed")
        finally:
            self.slots.release()

    def close(self):
        if self.pool:
            self.pool.shutdown()
