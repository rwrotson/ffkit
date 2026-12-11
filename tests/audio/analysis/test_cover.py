import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

from ffkit import FFmpegError, FFmpegProcessError
from ffkit.audio import embedded_cover, render


def test_embedded_cover_without_image(make_tone: Callable[..., None], tmp_path: Path) -> None:
    source = tmp_path / "source.wav"
    make_tone(source)

    assert embedded_cover(source) is None


def test_embedded_cover_reports_probe_failure(tmp_path: Path) -> None:
    broken = tmp_path / "broken.mp3"
    broken.write_bytes(b"invalid audio")

    with pytest.raises(FFmpegProcessError):
        embedded_cover(broken)


def test_embedded_cover_rejects_empty_extraction(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = tmp_path / "source.mp3"
    source.touch()
    report = b'{"streams":[{"index":1,"disposition":{"attached_pic":1}}]}'
    monkeypatch.setattr("ffkit._ffmpeg.probe.run", lambda *args, **kwargs: report)
    monkeypatch.setattr("ffkit.audio.analysis.cover.run", lambda *args, **kwargs: b"")

    with pytest.raises(FFmpegError, match="Could not decode embedded cover"):
        embedded_cover(source)


def test_embedded_cover_reads_jpeg_bytes(make_tone: Callable[..., None], tmp_path: Path) -> None:
    source = tmp_path / "source.wav"
    make_tone(source)
    image = tmp_path / "cover.png"
    subprocess.run(  # noqa: S603 - Fixed FFmpeg fixture command.
        [  # noqa: S607 - FFmpeg is resolved from PATH.
            "ffmpeg",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=32x32:d=0.1",
            "-frames:v",
            "1",
            "-y",
            str(image),
        ],
        check=True,
    )
    encoded = tmp_path / "with-cover.mp3"
    render(source, encoded, cover=image)

    cover = embedded_cover(encoded)

    assert cover is not None
    assert cover.startswith(b"\xff\xd8")


def test_video_track_is_not_a_cover(make_video: Callable[..., None], tmp_path: Path) -> None:
    source = tmp_path / "video.mp4"
    make_video(source)

    assert embedded_cover(source) is None


@pytest.mark.parametrize("index", ["null", "-1", "true"])
def test_embedded_cover_rejects_invalid_picture_index(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    index: str,
) -> None:
    source = tmp_path / "source.mp3"
    source.touch()
    report = f'{{"streams":[{{"index":{index},"disposition":{{"attached_pic":1}}}}]}}'
    monkeypatch.setattr("ffkit._ffmpeg.probe.run", lambda *args, **kwargs: report.encode())

    with pytest.raises(FFmpegError, match="Invalid picture index") as error:
        embedded_cover(source)
    assert error.value.command[-1] == str(source)
