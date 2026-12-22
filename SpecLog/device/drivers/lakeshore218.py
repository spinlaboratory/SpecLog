"""Lake Shore 218 single-channel and all-channel Kelvin readings."""

from .base import GenericDriver


class LakeShore218Driver(GenericDriver):
    def response(self, command, text):
        if command.upper().startswith("KRDG?"):
            fields = text.strip().split(",")
            if len(fields) not in (1, 8):
                raise ValueError("Unexpected number of Lake Shore readings")
            for value in fields:
                if not float(value) >= 0:
                    raise ValueError("Invalid Kelvin reading")
        return text
