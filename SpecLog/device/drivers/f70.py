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
    defaults = {
        "id_command": "$ID1",
        "termination": "\r",
        "delimiter": ",",
        "index": 1,
    }
    measurements = {
        "helium_discharge_temperature": "$TE1",
        "water_outlet_temperature": "$TE2",
        "water_inlet_temperature": "$TE3",
        "compressor_pressure": "$PR1",
        "status": "$STA",
    }
    indicators = (
        "Compressor Run", "*Motor Temperature", "*Phase Sequence/Fuse",
        "*Helium Temperature", "*Water Temperature", "*Water Flow",
        "*Oil Level", "*Pressure", "Solenoid",
    )

    @classmethod
    def measurement(cls, name, selector):
        mode = selector.lower()
        if mode not in {"enabled", "disabled"}:
            return super().measurement(name, selector)
        if name not in cls.measurements:
            raise ValueError(f"Unknown F70 measurement {name!r}")
        if mode == "disabled":
            return None
        result = {"command": cls.measurements[name]}
        if name == "status":
            result.update(bits=9, bit_static="301", indicators=list(cls.indicators))
        return result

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
