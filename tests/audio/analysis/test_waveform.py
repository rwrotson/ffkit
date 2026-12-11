import importlib
import math
import subprocess
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest

from ffkit import CancelledError, InvalidInputError, SourceChangedError, SourceNotFoundError
from ffkit.audio import AudioInfo, ChannelPeaks, Loudness, Waveform, measure_loudness, waveform

waveform_module = importlib.import_module("ffkit.audio.analysis.waveform")

STEREO_INFO = AudioInfo(duration=1.0, sample_rate=48000, channels=2, codec="pcm_s16le")


def _render(path: Path, source: str, *options: str) -> None:
    subprocess.run(  # noqa: S603 - Fixed FFmpeg fixture command.
        [  # noqa: S607 - FFmpeg is resolved from PATH.
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            source,
            *options,
            "-y",
            str(path),
        ],
        check=True,
    )


def _stderr(lines: list[str]) -> Iterator[bytes]:
    data = b"".join(f"[Parsed_ametadata_1 @ 0x1] {line}\n".encode() for line in lines)
    return iter([data[pos : pos + 7] for pos in range(0, len(data), 7)])


def test_waveform_matches_loudness_measurement(
    make_tone: Callable[..., None],
    tmp_path: Path,
) -> None:
    source = tmp_path / "tone.wav"
    make_tone(source, duration=3)

    result = waveform(source)
    loudness = measure_loudness(source)

    assert result.loudness == loudness
    assert loudness.lufs is not None
    assert loudness.true_peak_db is not None
    peak = max(max(channel.maximum) for channel in result.channels)
    assert 20 * math.log10(peak) == pytest.approx(loudness.true_peak_db, abs=0.1)
    momentary = [value for value in result.momentary_lufs if value is not None]
    mean_power = sum(10 ** (value / 10) for value in momentary) / len(momentary)
    assert 10 * math.log10(mean_power) == pytest.approx(loudness.lufs, abs=0.5)


@pytest.mark.parametrize("bins", [1, 7, 400, 2000])
def test_waveform_returns_requested_bins(
    make_tone: Callable[..., None],
    tmp_path: Path,
    bins: int,
) -> None:
    source = tmp_path / "tone.wav"
    make_tone(source)

    result = waveform(source, bins=bins)

    assert len(result.momentary_lufs) == bins
    assert result.bin_duration == pytest.approx(2 / bins)
    assert [len(peaks) for peaks in (result.channels[0].minimum, result.channels[0].maximum)] == [
        bins,
        bins,
    ]
    assert all(value is not None for value in result.momentary_lufs)


def test_waveform_places_a_delayed_stereo_onset(tmp_path: Path) -> None:
    source = tmp_path / "step.wav"
    _render(
        source,
        "aevalsrc=if(lt(t\\,1)\\,0\\,0.5*sin(2*PI*997*t))"
        "|if(lt(t\\,1)\\,0\\,-0.25*sin(2*PI*997*t)):s=48000:d=3",
    )

    result = waveform(source, bins=30)
    left, right = result.channels

    assert result.momentary_lufs[:9] == (None,) * 9
    assert all(value is not None for value in result.momentary_lufs[11:])
    assert max(left.maximum[:9]) == 0
    assert left.maximum[15] == pytest.approx(0.5, abs=0.01)
    assert left.minimum[15] == pytest.approx(-0.5, abs=0.01)
    assert right.maximum[15] == pytest.approx(0.25, abs=0.01)
    assert right.minimum[15] == pytest.approx(-0.25, abs=0.01)
    assert result.peak_levels()[15] == pytest.approx(0.5, abs=0.01)


@pytest.mark.parametrize(
    ("source", "start", "end"),
    [
        ("sine=duration=2:samples_per_frame=4410,asetpts=PTS+2/TB", 2, 4),
        ("sine=duration=2:samples_per_frame=4410,asetpts=PTS+gte(T\\,1)/TB", 0, 3),
    ],
)
def test_waveform_preserves_container_timestamps(
    tmp_path: Path,
    source: str,
    start: int,
    end: int,
) -> None:
    path = tmp_path / "timeline.mkv"
    _render(path, f"color=duration=5:size=16x16[out0];{source}[out1]", "-c:a", "pcm_s16le")
    result = waveform(path, bins=50)

    assert result.bin_duration == pytest.approx(0.1)
    assert result.loudness == measure_loudness(path)
    assert max(result.peak_levels()[: start * 10], default=0.0) <= 0.002
    assert result.momentary_lufs[: start * 10] == (None,) * (start * 10)
    assert result.peak_levels()[end * 10 :] == (0.0,) * (50 - end * 10)
    assert result.momentary_lufs[end * 10 :] == (None,) * (50 - end * 10)
    assert result.peak_levels()[start * 10 + 3] > 0
    assert result.momentary_lufs[start * 10 + 3] is not None
    if start == 0:
        assert result.peak_levels()[11:19] == (0.0,) * 8
        assert result.momentary_lufs[10:20] == (None,) * 10
        assert result.momentary_lufs[23] is not None


def test_waveform_places_peaks_on_fractional_bin_boundaries(tmp_path: Path) -> None:
    source = tmp_path / "tail.wav"
    _render(source, "aevalsrc=if(gte(t\\,0.9)\\,0.5\\,0):s=48000:d=1")

    result = waveform(source, bins=100_000)

    assert result.bin_duration == pytest.approx(0.00001)
    (channel,) = result.channels
    onset = next(index for index, value in enumerate(channel.maximum) if value > 0.1)
    assert onset == pytest.approx(90_000, abs=5)
    assert channel.maximum[-1] == pytest.approx(0.5, abs=0.001)


@pytest.mark.parametrize("amplitude", [-0.25, 0.25])
def test_waveform_reports_extrema_for_constant_signal(tmp_path: Path, amplitude: float) -> None:
    source = tmp_path / "constant.wav"
    _render(source, f"aevalsrc={amplitude}:s=48000:d=1")

    (channel,) = waveform(source, bins=4).channels

    assert channel.minimum == pytest.approx((amplitude,) * 4, abs=0.001)
    assert channel.maximum == pytest.approx((amplitude,) * 4, abs=0.001)


def test_waveform_of_short_and_silent_audio(tmp_path: Path) -> None:
    short = tmp_path / "short.wav"
    silent = tmp_path / "silent.wav"
    _render(short, "sine=duration=0.13")
    _render(silent, "anullsrc=r=44100:cl=mono:d=0.6")

    short_result = waveform(short, bins=50)
    silent_result = waveform(silent)

    assert len(short_result.momentary_lufs) == 50
    assert max(short_result.channels[0].maximum) > 0
    assert silent_result.momentary_lufs == (None,) * 400
    assert silent_result.loudness.lufs is None
    assert silent_result.peak_levels() == (0.0,) * 400


def test_waveform_respects_cancellation_and_string_paths(
    make_tone: Callable[..., None],
    tmp_path: Path,
) -> None:
    source = tmp_path / "tone.wav"
    make_tone(source, duration=1)

    with pytest.raises(CancelledError):
        waveform(source, cancelled=lambda: True)
    assert waveform(str(source), bins=10) == waveform(source, bins=10)


def test_waveform_rejects_invalid_input(tmp_path: Path) -> None:
    with pytest.raises(InvalidInputError, match="at least one bin"):
        waveform(tmp_path / "song.wav", bins=0)
    with pytest.raises(SourceNotFoundError):
        waveform(tmp_path / "missing.wav", info=STEREO_INFO)


def test_waveform_parses_metadata_across_chunks(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    source = tmp_path / "song.wav"
    source.touch()
    momentary = ["-120.691"] * 3 + ["-20", "-inf", "-20"]
    lines = [
        line
        for index, value in enumerate(momentary)
        for line in (
            f"frame:{index} pts:{index * 4800} pts_time:{index / 10}",
            f"lavfi.r128.M={value}",
        )
    ]
    lines += [
        "lavfi.r128.I=-21.000",
        "lavfi.r128.true_peak=0.500",
    ]

    def output(
        *args: object,
        on_stderr: Callable[[bytes], None],
        **kwargs: object,
    ) -> Iterator[bytes]:
        for chunk in _stderr(lines):
            on_stderr(chunk)
        samples = np.array([[-0.1, 0.0], [0.1, 0.05]] * 24_000, dtype="<f4")
        for scale in range(1, 6):
            yield (samples * [scale, 1]).astype("<f4").tobytes()

    monkeypatch.setattr(waveform_module, "iter_output", output)

    result = waveform(source, bins=4, info=STEREO_INFO)

    assert result.bin_duration == 0.25
    assert result.loudness.lufs == -21.0
    assert result.loudness.true_peak_db == pytest.approx(-6.02, abs=0.01)
    assert result.momentary_lufs == (-20.0, -23.0, -23.0, None)
    assert result.channels == (
        ChannelPeaks(minimum=(-0.1, -0.2, -0.3, -0.5), maximum=(0.1, 0.2, 0.3, 0.5)),
        ChannelPeaks(minimum=(0.0,) * 4, maximum=(0.05,) * 4),
    )


def test_waveform_without_decoded_audio(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    source = tmp_path / "song.wav"
    source.touch()

    def empty(*args: object, **kwargs: object) -> Iterator[bytes]:
        yield from ()

    monkeypatch.setattr(waveform_module, "iter_output", empty)

    result = waveform(source, bins=3, info=STEREO_INFO)

    assert result.momentary_lufs == (None, None, None)
    assert result.channels == ()
    assert result.peak_levels(floor_db=-60) == (0.0, 0.0, 0.0)


def test_waveform_rejects_changed_source(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    source = tmp_path / "song.wav"
    source.touch()

    def change_source(*args: object, **kwargs: object) -> Iterator[bytes]:
        source.write_bytes(b"changed")
        yield from ()

    monkeypatch.setattr(waveform_module, "iter_output", change_source)
    with pytest.raises(SourceChangedError, match="changed during waveform"):
        waveform(source, info=STEREO_INFO)


def test_waveform_display_levels() -> None:
    result = Waveform(
        bin_duration=1,
        loudness=Loudness(lufs=-14, true_peak_db=0),
        momentary_lufs=(None, -90.0, -30.0, 3.0),
        channels=(
            ChannelPeaks(minimum=(0.0, -0.031623, -0.5, -1.2), maximum=(0.0, 0.0005, 0.1, 1.0)),
            ChannelPeaks(minimum=(0.0, 0.0, -0.1, 0.0), maximum=(0.0, 0.0, 0.25, 0.5)),
        ),
    )

    assert result.peak_levels() == (0.0, 0.032, 0.5, 1.0)
    assert result.peak_levels(floor_db=-60) == (0.0, 0.5, 0.9, 1.0)
    assert result.loudness_levels() == (0.0, 0.0, 0.5, 1.0)
    assert result.loudness_levels(floor_lufs=-120) == (0.0, 0.25, 0.75, 1.0)
    for floor in (0.0, math.nan):
        with pytest.raises(InvalidInputError, match="Display floor"):
            result.peak_levels(floor_db=floor)
        with pytest.raises(InvalidInputError, match="Display floor"):
            result.loudness_levels(floor_lufs=floor)


def test_peaks_combine_fragmented_pcm_and_clamp_tail() -> None:
    peaks = waveform_module._Peaks(2, channels=2, samples_per_bin=1.5)
    samples = np.array([(0.1, 0.2), (-0.4, 0.3), (-0.3, -0.5), (0.9, 0.2)], dtype="<f4")
    data = samples.tobytes()
    for pos in range(0, len(data), 3):
        peaks.feed(data[pos : pos + 3])

    assert peaks.channels() == (
        ChannelPeaks(minimum=(-0.4, -0.3), maximum=(0.1, 0.9)),
        ChannelPeaks(minimum=(0.2, -0.5), maximum=(0.3, 0.2)),
    )


def test_peaks_keep_zero_for_empty_bins() -> None:
    peaks = waveform_module._Peaks(3, channels=1, samples_per_bin=0.5)
    peaks.feed(np.array([0.1, 0.4], dtype="<f4").tobytes())

    assert peaks.channels() == (ChannelPeaks(minimum=(0.1, 0, 0.4), maximum=(0.1, 0, 0.4)),)
