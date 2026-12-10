import errno
import logging
import os
import selectors
import subprocess
import tempfile
import time
from collections.abc import Callable, Generator, Sequence
from contextlib import nullcontext
from typing import IO, Literal, cast

from ffkit.errors import CancelledError, FFmpegNotFoundError, FFmpegProcessError, FFmpegTimeoutError

log = logging.getLogger(__name__)

type Cancelled = Callable[[], bool]

ERROR_TAIL_LIMIT = 1000
CHUNK_SIZE = 65536
CANCEL_POLL_INTERVAL = 0.1
# Exit wait after EOF when the caller sets no total deadline.
EXIT_GRACE = 5

# Errors that mean the executable itself cannot be started.
START_ERRNOS = frozenset({errno.ENOENT, errno.EACCES, errno.ENOEXEC, errno.ENOTDIR})


def check_cancelled(cancelled: Cancelled | None) -> None:
    """Raise when the caller has requested cancellation."""
    if cancelled is not None and cancelled():
        raise CancelledError("Operation cancelled")


def error_tail(errors: IO[bytes]) -> str:
    """Return the last ``ERROR_TAIL_LIMIT`` bytes of a captured stderr file."""
    errors.seek(0, os.SEEK_END)
    errors.seek(max(0, errors.tell() - ERROR_TAIL_LIMIT))
    return errors.read().decode(errors="replace")


def stop(process: subprocess.Popen[bytes], *, grace: float | None = None) -> None:
    """Stop a process that is still running and close its pipes.

    Without ``grace`` the process is killed; with it, the process is terminated and killed only
    when it does not exit within ``grace`` seconds.
    """
    if process.poll() is None:
        if grace is None:
            process.kill()
            process.wait()
        else:
            process.terminate()
            try:
                process.wait(timeout=grace)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=grace)

    for pipe in (process.stdout, process.stderr):
        if pipe is not None:
            pipe.close()


def _spawn(
    command: Sequence[str],
    *,
    stdout: int | IO[bytes],
    stderr: int | IO[bytes],
) -> subprocess.Popen[bytes]:
    log.debug("ffmpeg_command command=%s", command)
    try:
        return subprocess.Popen(  # noqa: S603 - Fixed FFmpeg commands with separate arguments.
            list(command),
            stdin=subprocess.DEVNULL,
            stdout=stdout,
            stderr=stderr,
        )
    except OSError as error:
        if error.errno not in START_ERRNOS or error.filename not in {command[0], None}:
            raise
        raise FFmpegNotFoundError(command[0], command=command) from error


def _poll_interval(
    deadline: float | None,
    idle_timeout: float | None,
    cancelled: Cancelled | None,
) -> float | None:
    limits = [] if cancelled is None else [CANCEL_POLL_INTERVAL]
    if deadline is not None:
        limits.append(deadline - time.monotonic())
    if idle_timeout is not None:
        limits.append(idle_timeout)
    return max(0.0, min(limits)) if limits else None


def _wait_after_eof(
    process: subprocess.Popen[bytes],
    command: Sequence[str],
    deadline: float | None,
    cancelled: Cancelled | None,
) -> int:
    now = time.monotonic()
    exit_deadline = now + EXIT_GRACE if deadline is None else deadline
    while True:
        check_cancelled(cancelled)
        try:
            returncode = process.wait(timeout=_poll_interval(exit_deadline, None, cancelled))
        except subprocess.TimeoutExpired as error:
            if time.monotonic() >= exit_deadline:
                remaining = max(0, exit_deadline - now)
                raise FFmpegTimeoutError(
                    f"Did not exit within {remaining:.1f} s",
                    command=command,
                ) from error
        else:
            check_cancelled(cancelled)
            return returncode


def _check_timeouts(
    command: Sequence[str],
    *,
    timeout: float | None,
    deadline: float | None,
    idle_timeout: float | None,
    idle_since: float,
) -> None:
    now = time.monotonic()
    if deadline is not None and now >= deadline:
        raise FFmpegTimeoutError(f"Did not finish within {timeout} s", command=command)
    if idle_timeout is not None and now - idle_since >= idle_timeout:
        raise FFmpegTimeoutError(f"Produced no output for {idle_timeout} s", command=command)


def _ready_chunks(
    selector: selectors.BaseSelector,
    wait: float | None,
) -> Generator[tuple[int, bytes]]:
    for key, _ in selector.select(wait):
        chunk = os.read(key.fd, CHUNK_SIZE)
        if chunk:
            yield key.fd, chunk
        else:
            selector.unregister(key.fileobj)


def iter_output(  # noqa: PLR0913 - Separate process controls and output options.
    command: Sequence[str],
    *,
    pipe: Literal["stdout", "stderr"] = "stdout",
    timeout: float | None = None,
    idle_timeout: float | None = None,
    cancelled: Cancelled | None = None,
    on_stderr: Callable[[bytes], None] | None = None,
) -> Generator[bytes]:
    """Run a command and yield chunks of one output pipe until it exits successfully.

    ``timeout`` limits the run and ``idle_timeout`` the time between yielded chunks. Stderr is
    captured for process errors and delivered in chunks to ``on_stderr`` if supplied.
    """
    check_cancelled(cancelled)
    deadline = None if timeout is None else time.monotonic() + timeout
    with (
        nullcontext() if pipe == "stderr" or on_stderr is not None else tempfile.TemporaryFile()
    ) as errors:
        process = _spawn(
            command,
            stdout=subprocess.PIPE if pipe == "stdout" else subprocess.DEVNULL,
            stderr=subprocess.PIPE if errors is None else errors,
        )
        try:
            # The selected pipe was opened with PIPE above.
            output = cast(IO[bytes], process.stdout if pipe == "stdout" else process.stderr)
            output_fd = output.fileno()
            stderr_fd = None if process.stderr is None else process.stderr.fileno()

            tail = b""
            idle_since = time.monotonic()

            with selectors.DefaultSelector() as selector:
                selector.register(output, selectors.EVENT_READ)
                if stderr_fd is not None and stderr_fd != output_fd:
                    selector.register(stderr_fd, selectors.EVENT_READ)
                while selector.get_map():
                    check_cancelled(cancelled)
                    _check_timeouts(
                        command,
                        timeout=timeout,
                        deadline=deadline,
                        idle_timeout=idle_timeout,
                        idle_since=idle_since,
                    )
                    wait = _poll_interval(deadline, idle_timeout, cancelled)
                    for fd, chunk in _ready_chunks(selector, wait):
                        if fd == stderr_fd:
                            tail = (tail + chunk)[-ERROR_TAIL_LIMIT:]
                            if on_stderr is not None:
                                on_stderr(chunk)
                        if fd == output_fd:
                            yield chunk

                            # Time the consumer holds the generator is not FFmpeg idle time.
                            idle_since = time.monotonic()

            returncode = _wait_after_eof(process, command, deadline, cancelled)
            if returncode:
                stderr = tail.decode(errors="replace") if errors is None else error_tail(errors)
                raise FFmpegProcessError(returncode, stderr, command=command)
        finally:
            stop(process, grace=1)


def run(
    command: Sequence[str],
    *,
    pipe: Literal["stdout", "stderr"] = "stdout",
    timeout: float,
    cancelled: Cancelled | None = None,
) -> bytes:
    """Run a command to completion and return the selected output pipe."""
    return b"".join(iter_output(command, pipe=pipe, timeout=timeout, cancelled=cancelled))
