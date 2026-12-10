from ffkit.audio import Effects
from ffkit.audio._filters import audio_filters


def test_filters_use_fixed_notation_for_small_values() -> None:
    assert audio_filters(Effects(trim_start=1e-5, gain_db=1e-5)) == [
        "atrim=start=0.00001",
        "asetpts=PTS-STARTPTS",
        "volume=0.00001dB",
    ]


def test_filters_keep_order() -> None:
    assert audio_filters(Effects()) == []

    effects = Effects(
        trim_start=1,
        trim_end=4,
        gain_db=5,
        normalize_lufs=-14,
        limiter_ceiling_db=-1,
    )
    expected = [
        "atrim=start=1.0:end=4.0",
        "asetpts=PTS-STARTPTS",
        "volume=5.0dB",
        "loudnorm=I=-14.0:TP=-1:LRA=11:dual_mono=true",
        "alimiter=limit=0.89125094:level=false:latency=true",
    ]

    assert audio_filters(effects) == expected
    assert (
        audio_filters(effects.replace(limiter_ceiling_db=-3))[-1]
        == "alimiter=limit=0.70794578:level=false:latency=true"
    )

    assert audio_filters(effects, sample_rate=44100)[3:5] == [
        "loudnorm=I=-14.0:TP=-1:LRA=11:dual_mono=true",
        "aresample=44100",
    ]
    assert audio_filters(Effects(gain_db=1), sample_rate=44100) == ["volume=1.0dB"]

    assert audio_filters(Effects(trim_end=4))[:2] == [
        "atrim=start=0.0:end=4.0",
        "asetpts=PTS-STARTPTS",
    ]
