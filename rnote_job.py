"""Cooperative cancellation for the renderer and the app's own subprocesses."""
from __future__ import annotations

import os
import subprocess
import threading
import time
from contextlib import contextmanager


class Cancelled(Exception):
    """A deliberate stop, never a validation failure or a reason to retry."""


_local = threading.local()


@contextmanager
def cancellable(stop: threading.Event):
    previous = getattr(_local, "stop", None)
    _local.stop = stop
    try:
        checkpoint()
        yield
    finally:
        _local.stop = previous


def checkpoint():
    stop = getattr(_local, "stop", None)
    if stop is not None and stop.is_set():
        raise Cancelled()


def _process_group(child):
    # A private, unnamed job tracks only this converter invocation and its descendants.
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes as w
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    api.CreateJobObjectW.argtypes = [w.LPVOID, w.LPCWSTR]
    api.CreateJobObjectW.restype = w.HANDLE
    api.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
    api.AssignProcessToJobObject.restype = w.BOOL
    api.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
    api.TerminateJobObject.restype = w.BOOL
    api.CloseHandle.argtypes = [w.HANDLE]
    api.CloseHandle.restype = w.BOOL
    handle = api.CreateJobObjectW(None, None)
    if handle:
        if api.AssignProcessToJobObject(handle, int(child._handle)):
            return api, handle
        api.CloseHandle(handle)
    return None


def _terminate(child, group):
    if group and group[0].TerminateJobObject(group[1], 1):
        return
    if child.poll() is not None:
        return
    if os.name == "nt":
        # Some Windows hosts restrict nested jobs. Still target this child by PID only.
        try:
            subprocess.run(
                [os.path.join(os.environ["SystemRoot"], "System32", "taskkill.exe"),
                 "/PID", str(child.pid), "/T", "/F"],
                creationflags=subprocess.CREATE_NO_WINDOW, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2, check=False,
            )
        except (KeyError, OSError, subprocess.TimeoutExpired):
            pass
    if child.poll() is None:
        child.kill()


def run(command, *, timeout, input=None, check=False, **kwargs):
    """Like subprocess.run, but stop the child within a polling interval on Cancel."""
    checkpoint()
    if getattr(_local, "stop", None) is None:
        return subprocess.run(command, input=input, timeout=timeout, check=check, **kwargs)
    if input is not None:
        kwargs["stdin"] = subprocess.PIPE
    deadline = time.monotonic() + timeout
    with subprocess.Popen(command, **kwargs) as child:
        group = None
        try:
            group = _process_group(child)
            while True:
                checkpoint()
                left = deadline - time.monotonic()
                if left <= 0:
                    raise subprocess.TimeoutExpired(command, timeout)
                try:
                    stdout, stderr = child.communicate(input, timeout=min(.15, left))
                    break
                except subprocess.TimeoutExpired:
                    # The pending pipes continue in the same process, without resending input.
                    input = None
            checkpoint()
        except BaseException:
            _terminate(child, group)
            try:
                child.communicate(timeout=2)
            except (OSError, ValueError, subprocess.TimeoutExpired):
                pass
            raise
        finally:
            if group:
                group[0].CloseHandle(group[1])
        result = subprocess.CompletedProcess(command, child.returncode, stdout, stderr)
        if check:
            result.check_returncode()
        return result
