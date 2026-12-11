import math
from collections.abc import Iterator
from contextlib import contextmanager

from pydantic import BaseModel, ConfigDict, Field

from ffkit._ffmpeg.args import StrPath, existing_file, media_path
from ffkit._ffmpeg.probe import run_probe
from ffkit._ffmpeg.process import Cancelled
from ffkit.errors import FFmpegProcessError, NoAudioError
from ffkit.runtime import FFmpegRuntime


class AudioInfo(BaseModel):
    """Properties and tags of the first audio stream of a file."""

    model_config = ConfigDict(frozen=True)

    duration: float = Field(gt=0, allow_inf_nan=False)
    sample_rate: int = Field(gt=0)
    channels: int = Field(gt=0)
    codec: str
    bit_rate: int | None = Field(default=None, gt=0, description="Bits per second, if known")
    has_cover: bool = Field(default=False, description="Whether an attached picture is embedded")
    tags: dict[str, str] = Field(default_factory=dict)


def _int(value: object) -> int | None:
    try:
        number = int(str(value))
    except ValueError:
        return None
    return number if number > 0 else None


def _duration(value: object) -> float | None:
    try:
        duration = float(str(value))
    except ValueError:
        return None
    return duration if math.isfinite(duration) and duration > 0 else None


def probe(
    source: StrPath,
    *,
    cancelled: Cancelled | None = None,
    runtime: FFmpegRuntime = FFmpegRuntime(),
) -> AudioInfo:
    """Read the first audio stream; use the container duration when its duration is unavailable."""
    command = [
        runtime.ffprobe_path,
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        media_path(existing_file(source)),
    ]
    report = run_probe(command, timeout=runtime.process_timeout, cancelled=cancelled)
    streams = report.get("streams", [])
    audio_stream = next((stream for stream in streams if stream.get("codec_type") == "audio"), None)
    sample_rate = _int(audio_stream.get("sample_rate")) if audio_stream else None
    channels = _int(audio_stream.get("channels")) if audio_stream else None
    if audio_stream is None or sample_rate is None or channels is None:
        raise NoAudioError("File has no decodable audio stream")

    info = report.get("format", {})
    duration = _duration(audio_stream.get("duration")) or _duration(info.get("duration"))
    if duration is None:
        raise NoAudioError("File has no measurable audio duration")

    format_tags = {str(key).lower(): str(value) for key, value in info.get("tags", {}).items()}
    stream_tags = {
        str(key).lower(): str(value) for key, value in audio_stream.get("tags", {}).items()
    }
    bit_rate = _int(audio_stream.get("bit_rate"))
    if bit_rate is None and len(streams) == 1:
        bit_rate = _int(info.get("bit_rate"))
    return AudioInfo(
        duration=duration,
        sample_rate=sample_rate,
        channels=channels,
        codec=str(audio_stream.get("codec_name", "")),
        bit_rate=bit_rate,
        has_cover=any(stream.get("disposition", {}).get("attached_pic") == 1 for stream in streams),
        tags={**format_tags, **stream_tags},
    )


def _has_audio_stream(
    source: StrPath,
    cancelled: Cancelled | None,
    runtime: FFmpegRuntime,
) -> bool | None:
    command = [
        runtime.ffprobe_path,
        "-v",
        "error",
        "-select_streams",
        "a",
        "-show_entries",
        "stream=index",
        "-of",
        "json",
        media_path(source),
    ]
    try:
        report = run_probe(command, timeout=runtime.process_timeout, cancelled=cancelled)
    except FFmpegProcessError:
        return None
    return bool(report.get("streams"))


@contextmanager
def audio_stream_required(
    source: StrPath,
    *,
    cancelled: Cancelled | None = None,
    runtime: FFmpegRuntime,
) -> Iterator[None]:
    """Raise ``NoAudioError`` instead of an FFmpeg failure when the source has no audio stream."""
    try:
        yield
    except FFmpegProcessError as error:
        if _has_audio_stream(source, cancelled, runtime) is False:
            raise NoAudioError("File has no decodable audio stream") from error
        raise
