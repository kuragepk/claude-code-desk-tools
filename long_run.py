#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""long_run -- what an unattended run on this PC needs: tell whether a lock's holder lives, and stay awake.

A lock file left behind by a crash looks "old", which says nothing about whether the holder lives. Here the lock names
its holder by PID, and that decides.
Standard library only.
"""
from __future__ import annotations

import ctypes
import os
import pathlib
import time

LOCK_FRESH_SEC = 2 * 3600  # used only when the lock names no PID
CLOCK_SLACK_SEC = 2.0
STILL_ACTIVE = 259
ERROR_ACCESS_DENIED = 5
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
FILETIME_TO_EPOCH_SEC = 11644473600


def _kernel32() -> ctypes.WinDLL:
    k = ctypes.WinDLL("kernel32", use_last_error=True)  # our own instance, so argtypes do not leak to other callers
    k.OpenProcess.argtypes = [ctypes.c_uint32, ctypes.c_int, ctypes.c_uint32]
    k.OpenProcess.restype = ctypes.c_void_p
    k.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_uint32)]
    k.GetExitCodeProcess.restype = ctypes.c_int
    k.GetProcessTimes.argtypes = [ctypes.c_void_p, *[ctypes.POINTER(ctypes.c_uint64)] * 4]
    k.GetProcessTimes.restype = ctypes.c_int
    k.CloseHandle.argtypes = [ctypes.c_void_p]
    k.SetThreadExecutionState.argtypes = [ctypes.c_uint32]
    k.SetThreadExecutionState.restype = ctypes.c_uint32
    return k


def process_start(pid: int) -> float | None:
    """Start time of a running process in epoch seconds; None when there is no such process.
    0.0 means it runs but its start time cannot be read.
    Never os.kill(pid, 0) on Windows: 0 is CTRL_C_EVENT there, so that call would interrupt instead of ask."""
    if pid <= 0:
        return None
    if os.name != "nt":
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return None
        except PermissionError:
            pass
        return 0.0
    k = _kernel32()
    handle = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
    if not handle:
        return 0.0 if ctypes.get_last_error() == ERROR_ACCESS_DENIED else None
    try:
        code = ctypes.c_uint32()
        if not k.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value != STILL_ACTIVE:
            return None
        created, ignored = ctypes.c_uint64(), ctypes.c_uint64()
        if not k.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(ignored), ctypes.byref(ignored),
                                 ctypes.byref(ignored)):
            return 0.0
        return created.value / 1e7 - FILETIME_TO_EPOCH_SEC
    finally:
        k.CloseHandle(handle)


def lock_state(lock: pathlib.Path, now=time.time, started=process_start) -> tuple[str, int | None, float]:
    """("free" | "held" | "stale", the PID named in the lock, age in seconds).
    A process that started after the lock was last written reuses the PID and cannot be the holder.
    Only a lock with no PID in it falls back on age."""
    try:
        mtime = lock.stat().st_mtime
        text = lock.read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        return "free", None, 0.0
    age = now() - mtime
    if not text.isdigit():
        return ("held" if age < LOCK_FRESH_SEC else "stale"), None, age
    pid = int(text)
    start = started(pid)
    if start == 0.0:  # alive but unreadable, perhaps a system process on a reused PID: the lock's age decides
        return ("held" if age < LOCK_FRESH_SEC else "stale"), pid, age
    return ("held" if start is not None and start <= mtime + CLOCK_SLACK_SEC else "stale"), pid, age


def acquire(lock: pathlib.Path, now=time.time, started=process_start) -> bool:
    """Take the lock, or return False if a living run has it. Creating the file is the test, so two runs cannot both
    win. A dead holder's lock is moved away, then one more try."""
    for _ in range(2):
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            if lock_state(lock, now, started)[0] == "held":
                return False
            aside = lock.with_name(f"{lock.name}.{os.getpid()}.old")
            try:
                os.replace(lock, aside)
                aside.unlink()
            except OSError:
                return False
            continue
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
        return True
    return False


def release(lock: pathlib.Path, tries: int = 5, sleep=time.sleep) -> None:
    """Remove the lock if it is ours. A reader holding the file open for a moment makes unlink fail on Windows."""
    for attempt in range(tries):
        try:
            if lock.read_text(encoding="utf-8", errors="replace").strip() == str(os.getpid()):
                lock.unlink()
            return
        except FileNotFoundError:
            return
        except OSError:
            if attempt < tries - 1:
                sleep(0.2)


def keep_awake() -> bool:
    """Ask Windows not to idle-sleep while this process runs. The request ends with the process and leaves the power
    plan alone; a person can still put the PC to sleep. False when it could not be set."""
    if os.name != "nt":
        return False
    return _kernel32().SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED) != 0
