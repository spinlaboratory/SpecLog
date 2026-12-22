"""Lake Shore 218 single-channel and all-channel Kelvin readings."""

from .base import GenericDriver


class LakeShore218Driver(GenericDriver):
    defaults = {
        "data_bits": 7,
        "parity": 1,
        "termination": "\r\n",
        "delimiter": ",",
    }

    @classmethod
    def measurement(cls, name, selector):
        if selector.lower() == "disabled":
            return None
        key, _, value = selector.partition("=")
        if key.strip().lower() == "channel":
            channel = value.strip()
            if len(channel) != 1 or channel not in "12345678":
                raise ValueError(f"{name}: expected channel = 1 through 8")
            return {"command": f"KRDG?{channel}", "unit": "K"}
        if selector.lower() == "enabled":
            raise ValueError(f"{name}: specify channel = 1 through 8")
        return super().measurement(name, selector)

    def response(self, command, text):
        if command.upper().startswith("KRDG?"):
            fields = text.strip().split(",")
            if len(fields) not in (1, 8):
                raise ValueError("Unexpected number of Lake Shore readings")
            for value in fields:
                if not float(value) >= 0:
                    raise ValueError("Invalid Kelvin reading")
        return text
