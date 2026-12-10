from pathlib import Path

from ffkit._ffmpeg.args import (
    StrPath,
    ensure_distinct,
    existing_file,
    publish_output,
    temporary_sibling,
)
from ffkit._ffmpeg.process import Cancelled, check_cancelled
from ffkit.audio.analysis.cover import embedded_cover
from ffkit.runtime import FFmpegRuntime


def extract_cover(
    source: StrPath,
    destination: StrPath,
    *,
    overwrite: bool = True,
    cancelled: Cancelled | None = None,
    runtime: FFmpegRuntime = FFmpegRuntime(),
) -> Path | None:
    """Atomically extract the first embedded image as JPEG; return None when there is none.

    Pass ``overwrite=False`` to protect an existing destination at publication.
    """
    source, destination = existing_file(source), Path(destination)
    ensure_distinct(source, destination)

    image = embedded_cover(source, cancelled=cancelled, runtime=runtime)
    check_cancelled(cancelled)
    if image is None:
        return None

    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = temporary_sibling(destination, ".jpg")
    try:
        temporary.write_bytes(image)
        check_cancelled(cancelled)
        publish_output(temporary, destination, overwrite=overwrite)
    finally:
        temporary.unlink(missing_ok=True)
    return destination
