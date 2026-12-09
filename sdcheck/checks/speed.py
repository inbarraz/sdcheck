"""Sequential read/write throughput with the page cache bypassed (O_DIRECT)."""

from __future__ import annotations

import fcntl
import mmap
import os
import sys
import time

from sdcheck.registers import min_write_mbps
from sdcheck.report import INFO, PASS, SKIP, WARN, Finding

CHECK = "Speed"
# I/O size for the speed tests. macOS's AppleSDXC driver is ~2x slower with 4 MiB
# requests than with 1 MiB (measured: 41.6 vs 91.8 MB/s with dd); Linux is fine with 4 MiB.
CHUNK = (1 << 20) if sys.platform == "darwin" else (4 << 20)


F_NOCACHE = 48  # macOS fcntl: bypass the unified buffer cache


def open_dev(dev: str, flags: int) -> int:
    """Open a disk device with the OS cache bypassed (O_DIRECT / F_NOCACHE)."""
    fd = os.open(dev, flags | getattr(os, "O_DIRECT", 0))
    if sys.platform == "darwin":
        fcntl.fcntl(fd, F_NOCACHE, 1)
    return fd


def read_test(dev: str, total: int, offset: int = 0) -> float:
    """Return MB/s (decimal) for `total` bytes read sequentially from `offset`."""
    buf = mmap.mmap(-1, CHUNK)  # page-aligned, as O_DIRECT requires
    fd = open_dev(dev, os.O_RDONLY)
    try:
        os.preadv(fd, [buf], offset)  # warm-up: wakes a suspended card
        start = time.perf_counter()
        done = 0
        while done < total:
            n = os.preadv(fd, [buf], offset + done)
            if n <= 0:
                break
            done += n
        elapsed = time.perf_counter() - start
    finally:
        os.close(fd)
    return done / elapsed / 1e6


def write_test(dev: str, total: int, offset: int = 0) -> float:
    """DESTRUCTIVE. Return MB/s for `total` random bytes written + synced at `offset`."""
    buf = mmap.mmap(-1, CHUNK)
    buf.write(os.urandom(CHUNK))
    fd = open_dev(dev, os.O_WRONLY)
    try:
        start = time.perf_counter()
        done = 0
        while done < total:
            done += os.pwritev(fd, [buf], offset + done)
        os.fsync(fd)
        elapsed = time.perf_counter() - start
    finally:
        os.close(fd)
    return done / elapsed / 1e6


def wake(dev: str) -> None:
    """Touch the card so the host powers it up (for reading debugfs ios)."""
    try:
        buf = mmap.mmap(-1, 1 << 20)
        fd = open_dev(dev, os.O_RDONLY)
        try:
            os.preadv(fd, [buf], 0)
        finally:
            os.close(fd)
    except OSError:
        pass


def analyze(read_mbps: float | None, write_mbps: float | None, ceiling: float | None,
            ssr: dict | None, claimed_speed: float | None, sizes: tuple[int, int]) -> list[Finding]:
    out = []
    if ssr:
        grades = [g for g in (f"Class {ssr['speed_class']}" if ssr.get("speed_class") else "",
                              f"U{ssr['uhs_grade']}" if ssr.get("uhs_grade") else "",
                              f"V{ssr['video_class']}" if ssr.get("video_class") else "",
                              f"A{ssr['app_class']}" if ssr.get("app_class") else "") if g]
        out.append(Finding(CHECK, INFO, "Card's SD Status register claims: " + (", ".join(grades) or "no speed grade")))
    if read_mbps is None:
        out.append(Finding(CHECK, SKIP, "Read test not run (needs root)"))
    else:
        t = f"Sequential read: {read_mbps:.1f} MB/s ({sizes[0] >> 20} MiB)"
        if ceiling:
            t += f", bus ceiling ~{ceiling:.0f} MB/s"
        if claimed_speed and read_mbps < claimed_speed * 0.5:
            out.append(Finding(CHECK, WARN, t + f" - far below the claimed {claimed_speed:g} MB/s",
                               "Vendors quote best-case read speed, but less than half of it is a red flag."))
        else:
            out.append(Finding(CHECK, INFO, t))

    if write_mbps is None:
        out.append(Finding(CHECK, SKIP, "Write test not run (needs --destructive)"))
        return out
    t = f"Sequential write: {write_mbps:.1f} MB/s ({sizes[1] >> 20} MiB, synced)"
    promise, label = min_write_mbps(ssr or {})
    if promise and write_mbps < promise:
        out.append(Finding(CHECK, WARN, t + f" - below its own {label} rating ({promise} MB/s minimum)",
                           "Speed-class ratings guarantee a minimum sustained write speed."))
    elif promise:
        out.append(Finding(CHECK, PASS, t + f" - meets its {label} rating ({promise} MB/s)"))
    else:
        out.append(Finding(CHECK, INFO, t))
    return out
