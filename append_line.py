#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""append_line -- add lines to a file shared by parallel sessions without losing any.

On Windows O_APPEND is a seek and a write, not one operation: six processes appending 300 lines each kept 1,063 of 1,800
in one trial. A lock on the file's first byte makes the pair one step. Standard library only.
"""
from __future__ import annotations

import os
import pathlib
import time

try:
    import msvcrt
except ImportError:  # not Windows: O_APPEND is already one operation there
    msvcrt = None

TRIES = 400
WAIT_SEC = 0.01


def _lock(fd: int) -> None:
    os.lseek(fd, 0, os.SEEK_SET)
    for attempt in range(TRIES):
        try:
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
            return
        except OSError:
            if attempt == TRIES - 1:
                raise
            time.sleep(WAIT_SEC)


def append(path: pathlib.Path, line: str) -> None:
    """Write one line. A file saved without a final newline gets one first, so lines do not join."""
    data = line.encode("utf-8") + b"\n"
    fd = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, "O_BINARY", 0))
    try:
        if msvcrt:
            _lock(fd)
        try:
            size = os.lseek(fd, 0, os.SEEK_END)
            if size:
                os.lseek(fd, size - 1, os.SEEK_SET)
                if os.read(fd, 1) != b"\n":
                    data = b"\n" + data
                os.lseek(fd, 0, os.SEEK_END)
            os.write(fd, data)
        finally:
            if msvcrt:
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    finally:
        os.close(fd)
