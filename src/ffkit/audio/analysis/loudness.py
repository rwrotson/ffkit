import math
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict, Field

from ffkit._ffmpeg.args import StrPath, existing_file, media_path, source_fingerprint
from ffkit._ffmpeg.process import Cancelled, check_cancelled, iter_output
from ffkit.audio._filters import audio_filters
from ffkit.audio.analysis._ebur128 import EBUR128_FILTERS, Report, iter_lines
from ffkit.audio.analysis.probe import audio_stream_required
from ffkit.audio.analysis.silence import resolve_silence_trim
from ffkit.audio.defaults import DEFAULT_PEAK_CEILING_DB, DEFAULT_TARGET_LUFS
from ffkit.audio.effects import Effects
from ffkit.errors import InvalidInputError, SilentAudioError, SourceChangedError
from ffkit.runtime import FFmpegRuntime


class Loudness(BaseModel):
    """Integrated loudness and true peak; ``None`` when FFmpeg reports no finite value.

    ``fingerprint`` identifies the measured file and is set only for unfiltered measurements, which
    ``measure_normalization_gain(known=...)`` can reuse.
    """

    model_config = ConfigDict(frozen=True)

    lufs: float | None = Field(allow_inf_nan=False)
    true_peak_db: float | None = Field(allow_inf_nan=False)
    fingerprint: tuple[int, int, int] | None = None


def measure_loudness(
    source: StrPath,
    *,
    filters: Sequence[str] = (),
    cancelled: Cancelled | None = None,
    runtime: FFmpegRuntime = FFmpegRuntime(),
) -> Loudness:
    """Measure ITU-R BS.1770 integrated loudness and true peak after applying filters.

    Mono audio is measured as dual-mono, as it plays on two speakers.
    """
    report, fingerprint = _measure_report(source, filters, cancelled=cancelled, runtime=runtime)
    return Loudness(
        lufs=report.lufs(),
        true_peak_db=report.true_peak_db(),
        fingerprint=None if filters else fingerprint,
    )


def measure_true_peak(
    source: StrPath,
    *,
    cancelled: Cancelled | None = None,
    runtime: FFmpegRuntime = FFmpegRuntime(),
) -> float | None:
    """Measure true peak, including negative infinity for digital silence."""
    return measure_decoded_peak(source, cancelled=cancelled, runtime=runtime)


def measure_decoded_peak(
    source: StrPath,
    *,
    cancelled: Cancelled | None,
    runtime: FFmpegRuntime,
    demuxer: str | None = None,
) -> float | None:
    """Measure decoded true peak with an optional known input format."""
    report, _ = _measure_report(
        source,
        (),
        cancelled=cancelled,
        runtime=runtime,
        demuxer=demuxer,
    )
    return report.decoded_peak_db()


def _measure_report(
    source: StrPath,
    filters: Sequence[str],
    *,
    cancelled: Cancelled | None,
    runtime: FFmpegRuntime,
    demuxer: str | None = None,
) -> tuple[Report, tuple[int, int, int]]:
    source = existing_file(source)
    fingerprint = source_fingerprint(source)
    chain = [*filters, *EBUR128_FILTERS]

    command = [
        runtime.ffmpeg_path,
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "info",
        *(["-f", demuxer] if demuxer is not None else []),
        "-i",
        media_path(source),
        "-map",
        "0:a:0",
        "-vn",
        "-af",
        ",".join(chain),
        "-f",
        "null",
        "-",
    ]
    report = Report()
    output = iter_output(
        command,
        pipe="stderr",
        timeout=runtime.process_timeout,
        cancelled=cancelled,
    )
    with audio_stream_required(source, cancelled=cancelled, runtime=runtime):
        for line in iter_lines(output):
            report.read_line(line)

    if source_fingerprint(source) != fingerprint:
        raise SourceChangedError("Source audio changed during loudness measurement")

    return report, fingerprint


def _validate_gain_limits(target_lufs: float, peak_ceiling_db: float) -> None:
    if not (math.isfinite(target_lufs) and math.isfinite(peak_ceiling_db)):
        raise InvalidInputError("Loudness target and true peak ceiling must be finite")


def gain_for_target(
    loudness: Loudness,
    *,
    target_lufs: float = DEFAULT_TARGET_LUFS,
    peak_ceiling_db: float = DEFAULT_PEAK_CEILING_DB,
) -> float:
    """Return a fixed gain in 0.1 dB steps that reaches the target within the peak ceiling."""
    _validate_gain_limits(target_lufs, peak_ceiling_db)
    lufs, peak = loudness.lufs, loudness.true_peak_db
    if lufs is None:
        raise SilentAudioError("Cannot measure track loudness")
    gain = target_lufs - lufs
    if peak is not None:
        gain = min(gain, peak_ceiling_db - peak)

    rounded = round(gain, 1)
    if peak is not None and rounded > peak_ceiling_db - peak:
        rounded = round(rounded - 0.1, 1)
    return rounded


def measure_normalization_gain(  # noqa: PLR0913 - Gain options, cache, and FFmpeg runtime.
    source: StrPath,
    *,
    effects: Effects | None = None,
    target_lufs: float = DEFAULT_TARGET_LUFS,
    peak_ceiling_db: float = DEFAULT_PEAK_CEILING_DB,
    known: Loudness | None = None,
    cancelled: Cancelled | None = None,
    runtime: FFmpegRuntime = FFmpegRuntime(),
) -> float:
    """Measure processed audio and calculate a fixed gain within the true peak ceiling.

    Gain, loudness normalization, and the limiter of ``effects`` are ignored; trims apply.
    ``known`` is used instead of measuring only when no filters apply and its fingerprint matches
    the source file's size, mtime, and ctime.
    """
    _validate_gain_limits(target_lufs, peak_ceiling_db)
    source = existing_file(source)
    measured = (effects or Effects()).replace(
        gain_db=0,
        normalize_lufs=None,
        limiter_ceiling_db=None,
    )

    fingerprint = source_fingerprint(source)
    measured = resolve_silence_trim(measured, source, cancelled, runtime=runtime)
    filters = audio_filters(measured)

    if not filters and known is not None and known.fingerprint == fingerprint:
        check_cancelled(cancelled)
        loudness = known
    else:
        loudness = measure_loudness(source, filters=filters, cancelled=cancelled, runtime=runtime)

    if source_fingerprint(source) != fingerprint:
        raise SourceChangedError("Source audio changed during normalization")
    return gain_for_target(loudness, target_lufs=target_lufs, peak_ceiling_db=peak_ceiling_db)
