import math
from contextlib import closing

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel, ConfigDict, Field

from ffkit._ffmpeg.args import StrPath, existing_file, media_path, source_fingerprint
from ffkit._ffmpeg.process import Cancelled, iter_output
from ffkit.audio.analysis._ebur128 import (
    ABSOLUTE_GATE_LUFS,
    EBUR128_FILTERS,
    MOMENTARY_STEP,
    MOMENTARY_WINDOW,
    LineBuffer,
    Report,
)
from ffkit.audio.analysis.loudness import Loudness
from ffkit.audio.analysis.probe import AudioInfo, probe
from ffkit.audio.defaults import DEFAULT_DISPLAY_FLOOR_DB, DEFAULT_WAVEFORM_BINS
from ffkit.errors import InvalidInputError, SourceChangedError
from ffkit.runtime import FFmpegRuntime

# ebur128 upsamples to this rate to measure true peaks.
TRUE_PEAK_RATE = 192000

_PCM_DTYPE = np.dtype("<f4")


class ChannelPeaks(BaseModel):
    """Lowest and highest true-peak sample of one channel per bin, linear full scale."""

    model_config = ConfigDict(frozen=True)

    minimum: tuple[float, ...]
    maximum: tuple[float, ...]


class Waveform(BaseModel):
    """Per-bin momentary loudness and per-channel true peaks from one loudness measurement pass."""

    model_config = ConfigDict(frozen=True)

    bin_duration: float = Field(gt=0, description="Seconds covered by each bin")
    loudness: Loudness = Field(description="Integrated loudness and true peak of the source")
    momentary_lufs: tuple[float | None, ...] = Field(
        description="Power average of 400 ms momentary loudness; None at or below -70 LUFS",
    )
    channels: tuple[ChannelPeaks, ...]

    def peak_levels(self, *, floor_db: float | None = None) -> tuple[float, ...]:
        """Scale the highest absolute peak of each bin to 0..1, linearly or in dB above a floor."""
        levels = np.zeros(len(self.momentary_lufs))
        for channel in self.channels:
            levels = np.maximum(levels, -np.array(channel.minimum))
            levels = np.maximum(levels, np.array(channel.maximum))
        if floor_db is not None:
            levels = _decibel_scale(20 * np.log10(np.maximum(levels, 1e-12)), floor_db)
        return tuple(round(float(level), 3) for level in np.minimum(levels, 1))

    def loudness_levels(self, *, floor_lufs: float = DEFAULT_DISPLAY_FLOOR_DB) -> tuple[float, ...]:
        """Scale momentary loudness from ``floor_lufs``..0 LUFS to 0..1."""
        values = np.array([floor_lufs if value is None else value for value in self.momentary_lufs])
        return tuple(round(float(level), 3) for level in _decibel_scale(values, floor_lufs))


def _decibel_scale(values: npt.NDArray[np.float64], floor: float) -> npt.NDArray[np.float64]:
    if not math.isfinite(floor) or floor >= 0:
        raise InvalidInputError("Display floor must be a finite level below 0 dB")
    return np.clip((values - floor) / -floor, 0, 1)


class _Momentary:
    """Power average of momentary loudness blocks per bin."""

    def __init__(self, bins: int, bin_duration: float) -> None:
        self.bin_duration = bin_duration
        self.power = np.zeros(bins)
        self.blocks = np.zeros(bins, dtype=np.int64)
        self.runs: list[tuple[float, float]] = []

    def add(self, time: float, lufs: float | None) -> None:
        # Allow timestamp rounding in containers with millisecond time bases.
        if self.runs and abs(time - self.runs[-1][1]) < MOMENTARY_STEP / 2:
            start, _ = self.runs[-1]
            self.runs[-1] = (start, time + MOMENTARY_STEP)
        else:
            start = time
            self.runs.append((start, time + MOMENTARY_STEP))

        # Wait for a full window and place the measurement at its centre.
        end = time + MOMENTARY_STEP
        if end - start < MOMENTARY_WINDOW - 0.001:
            return

        centre = end - MOMENTARY_WINDOW / 2
        index = self._bin(centre)
        if lufs is not None and lufs > ABSOLUTE_GATE_LUFS:
            self.power[index] += 10 ** (lufs / 10)
        self.blocks[index] += 1

    def _bin(self, time: float) -> int:
        return max(0, min(int(time / self.bin_duration), len(self.power) - 1))

    def lufs(self) -> tuple[float | None, ...]:
        mean = np.zeros_like(self.power)
        for start, end in self.runs:
            if end - start < MOMENTARY_WINDOW - 0.001:
                continue
            first = self._bin(start + 1e-9)
            last = self._bin(end - 1e-9)
            filled = np.flatnonzero(self.blocks[first : last + 1]) + first
            if not len(filled):
                continue

            # Extend the nearest measurement within this run, leaving gaps empty.
            indices = np.arange(first, last + 1)
            right = np.minimum(np.searchsorted(filled, indices), len(filled) - 1)
            left = np.maximum(right - 1, 0)
            nearest = np.where(indices - filled[left] <= filled[right] - indices, left, right)
            sources = filled[nearest]
            mean[indices] = self.power[sources] / self.blocks[sources]

        return tuple(
            round(10 * math.log10(power), 1)
            if power > 0 and 10 * math.log10(power) > ABSOLUTE_GATE_LUFS
            else None
            for power in mean
        )


class _Peaks:
    """Reduce upsampled PCM samples into bins on the waveform time grid."""

    def __init__(self, bins: int, channels: int, samples_per_bin: float) -> None:
        self.bins = bins
        self.samples_per_bin = samples_per_bin
        self.channel_count = channels
        self.frame_bytes = channels * _PCM_DTYPE.itemsize
        self.pending = b""
        self.frames = 0
        self.minimum = np.full((bins, channels), math.inf, dtype=np.float32)
        self.maximum = np.full((bins, channels), -math.inf, dtype=np.float32)

    def feed(self, chunk: bytes) -> None:
        data = self.pending + chunk
        end = len(data) // self.frame_bytes * self.frame_bytes
        self.pending = data[end:]
        if not end:
            return
        samples = np.frombuffer(
            data,
            dtype=_PCM_DTYPE,
            count=end // _PCM_DTYPE.itemsize,
        ).reshape(-1, self.channel_count)
        stop = self.frames + len(samples)
        first = min(int(self.frames / self.samples_per_bin), self.bins - 1)
        last = min(int((stop - 1) / self.samples_per_bin), self.bins - 1)
        if first == last:
            self.minimum[first] = np.fmin(self.minimum[first], np.fmin.reduce(samples, axis=0))
            self.maximum[first] = np.fmax(self.maximum[first], np.fmax.reduce(samples, axis=0))
        else:
            # Use sample positions to avoid accumulating fractional samples from earlier bins.
            positions = np.arange(self.frames, stop, dtype=np.float64)
            indices = np.minimum(positions / self.samples_per_bin, self.bins - 1).astype(np.intp)
            edges = np.concatenate(([0], np.flatnonzero(indices[1:] != indices[:-1]) + 1))
            bins = indices[edges]
            self.minimum[bins] = np.fmin(
                self.minimum[bins],
                np.fmin.reduceat(samples, edges, axis=0),
            )
            self.maximum[bins] = np.fmax(
                self.maximum[bins],
                np.fmax.reduceat(samples, edges, axis=0),
            )
        self.frames = stop

    def channels(self) -> tuple[ChannelPeaks, ...]:
        if not self.frames:
            return ()
        return tuple(
            ChannelPeaks(
                minimum=tuple(
                    round(float(value), 5) if math.isfinite(value) else 0.0 for value in minimum
                ),
                maximum=tuple(
                    round(float(value), 5) if math.isfinite(value) else 0.0 for value in maximum
                ),
            )
            for minimum, maximum in zip(self.minimum.T, self.maximum.T, strict=True)
        )


def waveform(
    source: StrPath,
    *,
    bins: int = DEFAULT_WAVEFORM_BINS,
    info: AudioInfo | None = None,
    cancelled: Cancelled | None = None,
    runtime: FFmpegRuntime = FFmpegRuntime(),
) -> Waveform:
    """Measure loudness, momentary loudness, and true-peak minima and maxima per bin in one pass.

    Loudness matches ``measure_loudness()``. Peaks are read from audio upsampled like ebur128
    true-peak metering. The source is probed for its duration unless ``info`` is given.
    """
    if bins < 1:
        raise InvalidInputError("Waveform needs at least one bin")
    path = existing_file(source)
    info = info or probe(path, cancelled=cancelled, runtime=runtime)
    fingerprint = source_fingerprint(path)

    rate = max(TRUE_PEAK_RATE, info.sample_rate)
    bin_duration = info.duration / bins
    # Fill timestamp gaps on the peak branch without changing the loudness measurement.
    graph = ";".join(
        [
            "[0:a:0]asplit=2[loudness][peaks]",
            f"[loudness]{','.join(EBUR128_FILTERS)}[loudness_out]",
            f"[peaks]aresample={rate}:async=1:first_pts=0:min_hard_comp=0.002,"
            "aformat=sample_fmts=flt[peaks_out]",
        ],
    )

    command = [
        runtime.ffmpeg_path,
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "info",
        "-i",
        media_path(path),
        "-filter_complex",
        graph,
        "-map",
        "[loudness_out]",
        "-f",
        "null",
        "-",
        "-map",
        "[peaks_out]",
        "-ac",
        str(info.channels),
        "-c:a",
        "pcm_f32le",
        "-f",
        "f32le",
        "pipe:1",
    ]
    momentary = _Momentary(bins, bin_duration)
    report = Report(on_momentary=momentary.add)
    peaks = _Peaks(bins, info.channels, bin_duration * rate)
    lines = LineBuffer()

    def read_stderr(chunk: bytes) -> None:
        for line in lines.feed(chunk):
            report.read_line(line)

    output = iter_output(
        command,
        timeout=runtime.process_timeout,
        cancelled=cancelled,
        on_stderr=read_stderr,
    )
    with closing(output):
        for chunk in output:
            peaks.feed(chunk)
    report.read_line(lines.pending)

    if source_fingerprint(path) != fingerprint:
        raise SourceChangedError("Source audio changed during waveform measurement")

    return Waveform(
        bin_duration=bin_duration,
        loudness=Loudness(
            lufs=report.lufs(),
            true_peak_db=report.true_peak_db(),
            fingerprint=fingerprint,
        ),
        momentary_lufs=momentary.lufs(),
        channels=peaks.channels(),
    )
