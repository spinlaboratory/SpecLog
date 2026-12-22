"""Instrument framing independent of the physical transport."""


class GenericDriver:
    # Device settings explicitly provided by the user take precedence.
    defaults = {}

    @classmethod
    def measurement(cls, name, selector):
        """Return command defaults, or None to omit a disabled measurement."""
        return {"command": selector}

    def command(self, text):
        return text

    def response(self, command, text):
        return text
