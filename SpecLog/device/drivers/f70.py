"""Sumitomo F-70 readback framing, operating manual RS-232 appendix."""

from .base import GenericDriver


def checksum(text):
    register = 0xffff
    for byte in text.encode("ascii"):
        register ^= byte
        for _ in range(8):
            register = (register >> 1) ^ (0xa001 if register & 1 else 0)
    return f"{register:04X}"


class F70Driver(GenericDriver):
    def command(self, text):
        if len(text) not in (4, 8) or not text.startswith("$"):
            raise ValueError("Expected F70 command mnemonic and optional checksum")
        frame = text[:4] + checksum(text[:4])
        if len(text) == 8 and text != frame:
            raise ValueError("Incorrect F70 command checksum")
        return frame

    def response(self, command, text):
        frame = text.rstrip("\r\n")
        if (not frame.startswith(command[:4] + ",") or frame[-5:-4] != ","
                or frame[-4:].upper() != checksum(frame[:-4])):
            raise ValueError("Invalid F70 response or checksum")
        return frame[:-5]
