"""29 Nov: Telegram error text carries the bot token inside the address.
install() masks it in everything written to stdout and stderr: print, logging and uncaught tracebacks, threads included.
Call it before importing any library that sets up logging."""
import re
import sys

TOKEN = re.compile(r"\d{6,}:[A-Za-z0-9_-]{25,}")


def mask(text):
    return TOKEN.sub("<token>", str(text))


class _Masked:
    def __init__(self, stream):
        self._stream = stream

    def write(self, text):
        if not isinstance(text, str):
            return self._stream.write(text)
        self._stream.write(mask(text))
        return len(text)

    def writelines(self, lines):
        for line in lines:
            self.write(line)

    def __getattr__(self, name):
        return getattr(self._stream, name)


def install():
    for name in ("stdout", "stderr"):
        stream = getattr(sys, name)
        if stream is not None and not isinstance(stream, _Masked):
            setattr(sys, name, _Masked(stream))
