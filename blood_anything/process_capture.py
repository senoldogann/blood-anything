"""Bounded raw process observations for trusted tools, not an OS sandbox.

Each output channel has its own inclusive byte cap. Pipes are drained while
feeding stdin, so neither a full pipe nor a retained descendant pipe can be
mistaken for a completed observation. On failure POSIX signals only the new
process group; Windows terminates only the direct process.
"""

import errno
import os
from pathlib import Path
import selectors
import signal
import subprocess
import sys
import time

from .evidence import Observation


_CHUNK = 16 * 1024
_POLL_INTERVAL = 0.005
_CLEANUP_TIMEOUT = 2


class _CaptureOverflow(Exception):
    pass


class _CaptureDeadline(Exception):
    pass


def _remaining(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise _CaptureDeadline
    return left


def _pump(proc: subprocess.Popen, stdin: bytes, deadline: float, limit: int,
          cleanup_issues: list[str]) -> tuple[bytes, bytes]:
    # Windows selectors support sockets, not anonymous process pipes. Python
    # 3.12 adds nonblocking pipe descriptors there; the same bounded operations
    # use a short idle-only polling wait instead of a selector on that host.
    selector = selectors.DefaultSelector() if os.name == "posix" else None
    pending = {}
    buffers = {"stdout": bytearray(), "stderr": bytearray()}
    data = memoryview(stdin)
    offset = 0

    def close(kind: str) -> None:
        stream = pending.pop(kind)
        if selector is not None:
            selector.unregister(stream.fileno())
        stream.close()

    try:
        for kind, stream, event in (("stdin", proc.stdin, selectors.EVENT_WRITE),
                                    ("stdout", proc.stdout, selectors.EVENT_READ),
                                    ("stderr", proc.stderr, selectors.EVENT_READ)):
            assert stream is not None
            if kind == "stdin" and not stdin:
                stream.close()
                continue
            os.set_blocking(stream.fileno(), False)
            if selector is not None:
                selector.register(stream.fileno(), event, kind)
            pending[kind] = stream
        while pending:
            left = _remaining(deadline)
            ready = [key.data for key, _ in selector.select(left)] if selector is not None else list(pending)
            progress = False
            # One bounded operation per ready channel before reconsidering all
            # others and the deadline, even when a channel writes continuously.
            for kind in ready:
                _remaining(deadline)
                fd = pending[kind].fileno()
                try:
                    if kind == "stdin":
                        try:
                            count = os.write(fd, data[offset:offset + _CHUNK])
                        except OSError as error:
                            # communicate() treats early stdin closure as normal.
                            if (isinstance(error, BrokenPipeError)
                                    or (os.name == "nt" and error.errno == errno.EINVAL)):
                                close(kind)
                                progress = True
                                continue
                            raise
                        offset += count
                        progress = progress or count > 0
                        if offset == len(data):
                            close(kind)
                    else:
                        buffer = buffers[kind]
                        # At exactly the cap, read just one byte to distinguish
                        # clean EOF from overflow. Never retain the excess byte.
                        count = min(_CHUNK, limit + 1 - len(buffer))
                        part = os.read(fd, count)
                        progress = True
                        if not part:
                            close(kind)
                        elif len(buffer) + len(part) > limit:
                            raise _CaptureOverflow
                        else:
                            buffer.extend(part)
                except (BlockingIOError, InterruptedError):
                    # No data/capacity yet, not EOF or a completed observation.
                    continue
            if selector is None and not progress:
                time.sleep(min(_POLL_INTERVAL, _remaining(deadline)))
        # EOF alone is not an exit; wait only the remaining original deadline.
        proc.wait(timeout=_remaining(deadline))
        return bytes(buffers["stdout"]), bytes(buffers["stderr"])
    finally:
        if selector is not None:
            # Cleanup must not mask a preceding overflow or deadline failure.
            # Attempt every unregister, and close the selector even if any
            # unregister failed; the owned pipe ends are closed by the caller.
            try:
                for fd in tuple(selector.get_map()):
                    try:
                        selector.unregister(fd)
                    except (OSError, ValueError, KeyError):
                        cleanup_issues.append("selector unregister")
            finally:
                try:
                    selector.close()
                except OSError:
                    cleanup_issues.append("selector close")


def _close_pipes(proc: subprocess.Popen) -> list[str]:
    issues = []
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None and not stream.closed:
            try:
                stream.close()
            except OSError:
                issues.append("pipe close failed")
    return issues


def _abort(proc: subprocess.Popen) -> list[str]:
    issues = []
    # No poll/wait has reaped the process while channels are still open: keep
    # the PID reserved until the new session's group has been signaled. This
    # also covers a normal direct parent that exited while a descendant in
    # its group still holds a pipe. Never signal unrelated process IDs.
    # A cleanup error after a successful wait is different: that PID was
    # already reaped and may be reused. Do not send a signal in that case.
    if proc.returncode is None:
        try:
            if os.name == "posix":
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            else:
                proc.kill()
        except OSError:
            issues.append("process group termination" if os.name == "posix" else "process termination")
            # If group signaling itself failed, attempt only the direct child
            # and preserve uncertainty rather than claiming the group is gone.
            if os.name == "posix":
                try:
                    proc.kill()
                except OSError:
                    issues.append("direct process termination")
    issues.extend(_close_pipes(proc))
    if proc.returncode is None:
        try:
            proc.wait(timeout=_CLEANUP_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired):
            issues.append("direct process reap")
    return issues


def _failure(reason: str, issues: list[str] | None = None) -> Observation:
    if issues:
        reason += "; cleanup unconfirmed: " + ", ".join(issues)
    # Never present partial or truncated bytes as evidence of a process result.
    return Observation(b"", b"", None, reason)


def run_captured(argv: list[str], cwd: Path, stdin: bytes, timeout: int,
                 environment: dict[str, str] | None, limit: int) -> Observation:
    if (os.name not in ("posix", "nt") or not hasattr(os, "set_blocking")
            or (os.name == "nt" and sys.version_info < (3, 12))):
        return _failure("bounded process pipes unavailable on this platform")
    try:
        proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, bufsize=0, start_new_session=(os.name == "posix"),
                                env=environment)
    except OSError as error:
        return _failure(f"process start failed: {error.strerror}")
    # As in the previous communicate(timeout=...), the deadline starts after
    # process creation. The separate short cleanup grace is abort-only.
    deadline = time.monotonic() + timeout
    issues: list[str] = []
    try:
        out, err = _pump(proc, stdin, deadline, limit, issues)
    except _CaptureOverflow:
        return _failure("captured output exceeds limit", issues + _abort(proc))
    except (_CaptureDeadline, subprocess.TimeoutExpired):
        return _failure(f"timeout after {timeout} seconds", issues + _abort(proc))
    except (OSError, NotImplementedError) as error:
        reason = getattr(error, "strerror", None) or type(error).__name__
        return _failure(f"process pipe failure: {reason}", issues + _abort(proc))
    except BaseException as error:
        # Cancellation/interruption or an unexpected internal failure must still
        # release this invocation's resources, without hiding the exception.
        issues.extend(_abort(proc))
        if issues:
            error.add_note("cleanup unconfirmed: " + ", ".join(issues))
        raise
    issues.extend(_close_pipes(proc))
    if issues:
        return _failure("process pipe cleanup failed", issues)
    return Observation(out, err, proc.returncode)
