"""Instrument framing independent of the physical transport."""


class GenericDriver:
    def command(self, text):
        return text

    def response(self, command, text):
        return text
