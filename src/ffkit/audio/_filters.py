from ffkit._ffmpeg.args import ffmpeg_number
from ffkit.audio.defaults import LOUDNORM_RANGE, LOUDNORM_TRUE_PEAK_DB
from ffkit.audio.effects import Effects


def audio_filters(
    effects: Effects,
    *,
    sample_rate: int | None = None,
    limiter_ceiling_db: float | None = None,
) -> list[str]:
    """Build the FFmpeg audio filter chain for effects; ``trim_silence`` must be resolved first.

    ``sample_rate`` restores the source rate after loudness normalization, which outputs 192 kHz.
    """
    filters: list[str] = []

    if effects.trim_start or effects.trim_end is not None:
        trim = f"atrim=start={ffmpeg_number(effects.trim_start)}"
        if effects.trim_end is not None:
            trim += f":end={ffmpeg_number(effects.trim_end)}"
        filters.extend([trim, "asetpts=PTS-STARTPTS"])

    if effects.gain_db:
        filters.append(f"volume={ffmpeg_number(effects.gain_db)}dB")

    if effects.normalize_lufs is not None:
        filters.append(
            f"loudnorm=I={ffmpeg_number(effects.normalize_lufs)}"
            f":TP={LOUDNORM_TRUE_PEAK_DB}:LRA={LOUDNORM_RANGE}:dual_mono=true",
        )
        if sample_rate is not None:
            filters.append(f"aresample={sample_rate}")

    ceiling = effects.limiter_ceiling_db if limiter_ceiling_db is None else limiter_ceiling_db
    if ceiling is not None:
        filters.append(f"alimiter=limit={10 ** (ceiling / 20):.8f}:level=false:latency=true")

    return filters
