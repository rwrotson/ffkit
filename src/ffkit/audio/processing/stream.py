import math
from collections.abc import Generator
from contextlib import closing
from pathlib import Path

from ffkit._ffmpeg.args import StrPath, existing_file, ffmpeg_number, media_path
from ffkit._ffmpeg.process import Cancelled, check_cancelled, iter_output
from ffkit.audio._filters import audio_filters
from ffkit.audio.analysis.probe import audio_stream_required, probe
from ffkit.audio.analysis.silence import resolve_silence_trim
from ffkit.audio.effects import Effects
from ffkit.audio.encoding import Encoding, Mp3Encoding
from ffkit.errors import InvalidInputError
from ffkit.runtime import FFmpegRuntime

ID3_HEADER_SIZE = 10


def _encoded_audio(chunks: Generator[bytes]) -> Generator[bytes]:
    # FFmpeg can emit an ID3 tag without encoding any audio when the seek lands past EOF.
    prefix = bytearray()
    tag_end: int | None = None
    with closing(chunks):
        for chunk in chunks:
            prefix.extend(chunk)
            if tag_end is None:
                if len(prefix) < ID3_HEADER_SIZE:
                    continue
                tag_end = 0
                if prefix.startswith(b"ID3"):
                    size = sum(
                        byte << shift
                        for byte, shift in zip(
                            prefix[6:ID3_HEADER_SIZE],
                            (21, 14, 7, 0),
                            strict=True,
                        )
                    )
                    tag_end = ID3_HEADER_SIZE + size
            if len(prefix) > tag_end:
                yield bytes(prefix)
                prefix.clear()
                yield from chunks
                return


def _seeked_effects(effects: Effects, start: float) -> tuple[Effects, float] | None:
    source_offset = start + effects.trim_start
    trim_end = effects.trim_end
    if math.isinf(source_offset) or (trim_end is not None and source_offset >= trim_end):
        return None

    seeked = effects.replace(
        trim_start=0,
        trim_end=None if trim_end is None else trim_end - source_offset,
    )

    return seeked, source_offset


def stream(  # noqa: PLR0913 - Stream options plus the keyword-only FFmpeg runtime.
    source: StrPath,
    *,
    effects: Effects | None = None,
    start: float = 0,
    encoding: Encoding = Mp3Encoding(),
    cancelled: Cancelled | None = None,
    runtime: FFmpegRuntime = FFmpegRuntime(),
) -> Generator[bytes]:
    """Stream encoded source audio from a position after its trim start.

    With ``trim_silence``, the trimmed range is scanned before the first chunk; callers that seek
    often can pass bounds from ``detect_trim_bounds()`` as trims instead. A position at or past
    the end yields no chunks.
    """
    if not 0 <= start < math.inf:
        raise InvalidInputError("Stream start must not be negative or nonfinite")
    return _stream(
        existing_file(source).absolute(),
        effects or Effects(),
        start,
        encoding,
        cancelled,
        runtime=runtime,
    )


def _stream(  # noqa: PLR0913 - Arguments of stream() passed through.
    source: Path,
    effects: Effects,
    start: float,
    encoding: Encoding,
    cancelled: Cancelled | None,
    *,
    runtime: FFmpegRuntime,
) -> Generator[bytes]:
    check_cancelled(cancelled)
    info = (
        probe(source, cancelled=cancelled, runtime=runtime)
        if effects.trim_silence or effects.normalize_lufs is not None
        else None
    )
    effects = resolve_silence_trim(effects, source, cancelled, info=info, runtime=runtime)
    seeked = _seeked_effects(effects, start)
    if seeked is None:
        return
    seeked_effects, source_offset = seeked

    command = [
        runtime.ffmpeg_path,
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        ffmpeg_number(source_offset),
        "-i",
        media_path(source),
        "-vn",
        "-map",
        "0:a:0",
    ]

    filters = audio_filters(seeked_effects, sample_rate=None if info is None else info.sample_rate)
    if filters:
        command += ["-af", ",".join(filters)]
    command += [*encoding.codec_args(), "-f", encoding.muxer, "pipe:1"]

    with audio_stream_required(source, cancelled=cancelled, runtime=runtime):
        chunks = iter_output(
            command,
            idle_timeout=runtime.stream_idle_timeout,
            cancelled=cancelled,
        )
        yield from _encoded_audio(chunks)
