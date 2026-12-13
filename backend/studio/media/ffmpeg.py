"""Thin, logged subprocess wrappers for ffmpeg/ffprobe. Never uses a shell.

Every invocation logs its full argv. On failure an FFmpegError carries the command and the
stderr tail so it can be written to the job row and shown to the creator.
"""

from __future__ import annotations

import logging
import shlex
import subprocess
import sys
import tempfile
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path

log = logging.getLogger("studio.ffmpeg")

ProgressCb = Callable[[float], None]  # fraction 0..1


class FFmpegError(RuntimeError):
    def __init__(self, argv: Sequence[str], returncode: int, stderr: str):
        self.argv = list(argv)
        self.returncode = returncode
        self.stderr = stderr
        tail = "\n".join(stderr.strip().splitlines()[-25:])
        super().__init__(f"{argv[0]} exited with {returncode}\n$ {shlex.join(argv)}\n{tail}")


def _str_args(args: Sequence[str | Path | int | float]) -> list[str]:
    return [str(a) for a in args]


def ffprobe_json(args: Sequence[str | Path]) -> str:
    """Run ffprobe with the given args (no binary name); return stdout."""
    argv = ["ffprobe", "-v", "error", *_str_args(args)]
    log.debug("$ %s", shlex.join(argv))
    proc = subprocess.run(argv, capture_output=True, text=True)
    if proc.returncode != 0:
        raise FFmpegError(argv, proc.returncode, proc.stderr)
    return proc.stdout


def parse_progress_line(line: str, duration_ms: int | None) -> float | None:
    """Parse one `-progress` line; return a fraction if it is an out_time line."""
    key, _, value = line.strip().partition("=")
    if key not in ("out_time_us", "out_time_ms") or not duration_ms:  # out_time_ms is µs too
        return None
    try:
        us = int(value)
    except ValueError:  # "N/A" early in the run
        return None
    return max(0.0, min(1.0, us / 1000 / duration_ms))


def _detach_kwargs() -> dict:
    """Put the child in its own process group/session, per OS."""
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def run_ffmpeg(
    args: Sequence[str | Path | int | float],
    *,
    duration_ms: int | None = None,
    on_progress: ProgressCb | None = None,
    loglevel: str = "error",
) -> str:
    """Run `ffmpeg <args>`; stream progress; raise FFmpegError with stderr on failure.

    `args` excludes the binary and global flags; we add -hide_banner -nostdin -y and -progress.
    Returns stderr (use loglevel="info" for filters that report there, e.g. loudnorm, ssim).
    """
    argv = [
        "ffmpeg", "-hide_banner", "-nostdin", "-y", "-loglevel", loglevel,
        "-progress", "pipe:1", "-nostats", *_str_args(args),
    ]
    log.info("$ %s", shlex.join(argv))
    # stderr goes to a temp file so a chatty ffmpeg can never block on a full pipe.
    with tempfile.TemporaryFile(mode="w+") as err:
        # Own session: a terminal Ctrl-C reaches only Python, which then stops ffmpeg itself.
        # Otherwise ffmpeg could die first and the job would be marked failed, not requeued.
        proc = subprocess.Popen(
            argv, stdout=subprocess.PIPE, stderr=err, text=True, **_detach_kwargs()
        )
        assert proc.stdout is not None
        try:
            for line in proc.stdout:
                if on_progress:
                    frac = parse_progress_line(line, duration_ms)
                    if frac is not None:
                        on_progress(frac)
            rc = proc.wait()
        except BaseException:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
            raise
        err.seek(0)
        stderr = err.read()
        if rc != 0:
            raise FFmpegError(argv, rc, stderr)
    if on_progress:
        on_progress(1.0)
    return stderr


def stream_ffmpeg(args: Sequence[str | Path | int | float], chunk_bytes: int) -> Iterator[bytes]:
    """Run `ffmpeg <args>` whose output is `pipe:1` raw data and yield it in fixed-size chunks
    (the last may be short). Long recordings are analysed without ever being held in memory."""
    argv = ["ffmpeg", "-hide_banner", "-nostdin", "-loglevel", "error", *_str_args(args)]
    log.info("$ %s", shlex.join(argv))
    with tempfile.TemporaryFile(mode="w+") as err:
        proc = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=err, **_detach_kwargs())
        assert proc.stdout is not None
        try:
            while True:
                buf = proc.stdout.read(chunk_bytes)
                if not buf:
                    break
                yield buf
            rc = proc.wait()
        finally:
            if proc.poll() is None:  # consumer stopped early or an error
                proc.kill()
                proc.wait()
        if rc != 0:
            err.seek(0)
            raise FFmpegError(argv, rc, err.read())
