import math
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass

# BS.1770 absolute gate; ebur128 reports it when no block passes the gates.
ABSOLUTE_GATE_LUFS = -70.0

# ebur128 prints linear true peaks with three decimals, which loses precision below this level.
MIN_LINEAR_PEAK = 0.1

# Longest unterminated stderr line kept while waiting for a newline.
LINE_LIMIT = 8192

# ebur128 emits one metadata frame per 100 ms; momentary loudness covers the last 400 ms.
MOMENTARY_STEP = 0.1
MOMENTARY_WINDOW = 0.4

EBUR128_FILTERS = (
    "ebur128=peak=true:dualmono=true:metadata=1:framelog=quiet",
    "ametadata=mode=print",
)

_INTEGRATED = re.compile(rb"lavfi\.r128\.I=(\S+)")
_FRAME_TIME = re.compile(rb"\bframe:\s*\d+\s+pts:\S+\s+pts_time:(\S+)")
_MOMENTARY = re.compile(rb"lavfi\.r128\.M=(\S+)")
_LINEAR_PEAK = re.compile(rb"lavfi\.r128\.true_peak=(\S+)")
_SUMMARY_PEAK = re.compile(rb"^\s*Peak:\s+(\S+) dBFS")


@dataclass
class LineBuffer:
    """Split chunks into lines and keep the last unterminated line."""

    pending: bytes = b""

    def feed(self, chunk: bytes) -> list[bytes]:
        """Return complete lines from a chunk."""
        lines = (self.pending + chunk).split(b"\n")

        # Bound memory when FFmpeg writes a long line without a newline.
        self.pending = lines.pop()[-LINE_LIMIT:]
        return lines


def iter_lines(chunks: Iterable[bytes]) -> Iterator[bytes]:
    """Split output chunks into lines; the last, possibly empty, line has no terminator."""
    lines = LineBuffer()
    for chunk in chunks:
        yield from lines.feed(chunk)
    yield lines.pending


@dataclass
class Report:
    """Last ebur128 frame metadata and summary values printed by FFmpeg.

    ``on_momentary`` receives the frame timestamp and its momentary loudness.
    """

    on_momentary: Callable[[float, float | None], None] | None = None
    frame_time: float | None = None
    integrated: bytes | None = None
    linear_peak: bytes | None = None
    summary_peak: bytes | None = None

    def read_line(self, line: bytes) -> None:
        """Record a value from one stderr line."""
        if self.on_momentary is not None and (match := _FRAME_TIME.search(line)):
            self.frame_time = finite(match.group(1))
        elif match := _MOMENTARY.search(line):
            if self.on_momentary is not None and self.frame_time is not None:
                self.on_momentary(self.frame_time, finite(match.group(1)))
            self.frame_time = None
        elif match := _INTEGRATED.search(line):
            self.integrated = match.group(1)
        elif match := _LINEAR_PEAK.search(line):
            self.linear_peak = match.group(1)
        elif match := _SUMMARY_PEAK.match(line):
            self.summary_peak = match.group(1)

    def lufs(self) -> float | None:
        """Return integrated loudness, or ``None`` at or below the absolute gate."""
        lufs = finite(self.integrated)
        return None if lufs is None or lufs <= ABSOLUTE_GATE_LUFS else lufs

    def true_peak_db(self) -> float | None:
        """Return a finite true peak, or None when there is no finite measurement."""
        peak = self.decoded_peak_db()
        return None if peak == -math.inf else peak

    def decoded_peak_db(self) -> float | None:
        """Return the true peak, including negative infinity for measured digital silence."""
        if self.summary_peak == b"-inf":
            return -math.inf

        summary = finite(self.summary_peak)
        linear = finite(self.linear_peak)
        if linear is not None and linear >= MIN_LINEAR_PEAK:
            frame_peak = 20 * math.log10(linear)

            # The summary includes the final partial frame and has 0.1 dB precision.
            if summary is None or summary <= round(frame_peak, 1):
                return frame_peak
        return summary


def finite(value: bytes | None) -> float | None:
    """Parse a finite float, or return ``None``."""
    if value is None:
        return None
    try:
        number = float(value)
    except ValueError:
        return None
    return number if math.isfinite(number) else None
