from ffkit._ffmpeg.args import StrPath, existing_file, media_path
from ffkit._ffmpeg.probe import run_probe
from ffkit._ffmpeg.process import Cancelled, run
from ffkit.errors import FFmpegError
from ffkit.runtime import FFmpegRuntime


def attached_picture_index(
    source: StrPath,
    *,
    cancelled: Cancelled | None = None,
    runtime: FFmpegRuntime,
) -> int | None:
    """Return the stream index of the first attached picture, or None when there is none.

    Video streams without the ``attached_pic`` disposition, such as a music video, are not covers.
    """
    command = [
        runtime.ffprobe_path,
        "-v",
        "error",
        "-select_streams",
        "v",
        "-show_entries",
        "stream=index:stream_disposition=attached_pic",
        "-of",
        "json",
        media_path(existing_file(source)),
    ]
    report = run_probe(command, timeout=runtime.process_timeout, cancelled=cancelled)
    for stream in report.get("streams", []):
        if stream.get("disposition", {}).get("attached_pic") == 1:
            index = stream.get("index")
            if type(index) is not int or index < 0:
                raise FFmpegError("Invalid picture index in FFprobe report", command=command)
            return index
    return None


def embedded_cover(
    source: StrPath,
    *,
    cancelled: Cancelled | None = None,
    runtime: FFmpegRuntime = FFmpegRuntime(),
) -> bytes | None:
    """Return the first attached picture as JPEG bytes or None when no picture is present."""
    source = existing_file(source)
    index = attached_picture_index(source, cancelled=cancelled, runtime=runtime)
    if index is None:
        return None

    command = [
        runtime.ffmpeg_path,
        "-v",
        "error",
        "-i",
        media_path(source),
        "-map",
        f"0:{index}",
        "-frames:v",
        "1",
        "-c:v",
        "mjpeg",
        "-f",
        "image2pipe",
        "pipe:1",
    ]
    image = run(command, timeout=runtime.process_timeout, cancelled=cancelled)
    if not image:
        raise FFmpegError("Could not decode embedded cover", command=command)
    return image
