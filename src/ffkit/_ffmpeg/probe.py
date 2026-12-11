import json
from collections.abc import Sequence
from typing import Any

from ffkit._ffmpeg.process import Cancelled, run
from ffkit.errors import FFmpegError


def run_probe(
    command: Sequence[str],
    *,
    timeout: float,
    cancelled: Cancelled | None = None,
) -> dict[str, Any]:
    """Read an FFprobe JSON report and validate its object and stream containers."""
    output = run(command, timeout=timeout, cancelled=cancelled)
    try:
        report = json.loads(output)
    except (ValueError, RecursionError) as error:
        raise FFmpegError("Invalid FFprobe JSON report", command=command) from error

    if not isinstance(report, dict):
        raise FFmpegError("Invalid FFprobe JSON report", command=command)

    info = report.get("format", {})
    streams = report.get("streams", [])
    if (
        not isinstance(info, dict)
        or not isinstance(info.get("tags", {}), dict)
        or not isinstance(streams, list)
        or any(
            not isinstance(stream, dict)
            or not isinstance(stream.get("tags", {}), dict)
            or not isinstance(stream.get("disposition", {}), dict)
            for stream in streams
        )
    ):
        raise FFmpegError("Invalid FFprobe JSON report", command=command)
    return report
