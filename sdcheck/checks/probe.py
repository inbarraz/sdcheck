"""Built-in destructive capacity probe (for macOS, or Linux without f3).

Like f3probe: write uniquely tagged blocks at sample offsets across the whole
announced capacity (in random order), flush the card's cache by writing a large
filler region at the start of the card, then read every sample back.

  - every sample intact          -> the announced capacity is real
  - samples lost past some point -> 'limbo' fake (writes silently discarded)
  - a sample returns another
    sample's tag                 -> 'wraparound' fake (addresses alias)

The boundary is then narrowed down with extra rounds of samples. Like f3probe,
this samples the card rather than writing every byte.

Wraparound fakes ignore high address bits, so they wrap at a power of two R.
Samples are therefore also placed at every power-of-two edge (p - 4 KiB, p):
the sample at 2R - 4 KiB lands on the sample at R - 4 KiB, which then reads
back with the wrong tag.
"""

from __future__ import annotations

import hashlib
import mmap
import os
import random
import time

from sdcheck.checks.speed import CHUNK, open_dev
from sdcheck.report import FAIL, PASS, Finding

CHECK = "Real capacity"
BLOCK = 4096
MAGIC = b"SDCHECK1"
SAMPLES = 1024
REFINE_SAMPLES = 64
RESOLUTION = 64 << 20


def block_for(nonce: bytes, offset: int) -> bytes:
    head = MAGIC + nonce + offset.to_bytes(8, "little")
    return head + hashlib.shake_128(head).digest(BLOCK - len(head))


def classify(data: bytes, nonce: bytes, offset: int) -> tuple[str, int | None]:
    """'ok', ('alias', other_offset) or 'lost'."""
    if data == block_for(nonce, offset):
        return "ok", None
    if data[:16] == MAGIC + nonce:
        other = int.from_bytes(data[16:24], "little")
        if data == block_for(nonce, other):
            return "alias", other
    return "lost", None


def sample_offsets(lo: int, hi: int, n: int, size: int) -> list[int]:
    """~n block-aligned offsets in [lo, hi), plus the last block and power-of-two edges."""
    offs = set()
    span = hi - lo
    for i in range(n):
        offs.add(lo + (span * i // n) // BLOCK * BLOCK)
    p = 1 << 20
    while p < size:
        for o in (p - BLOCK, p):
            if lo <= o < hi:
                offs.add(o)
        p <<= 1
    if lo <= size - BLOCK < hi:
        offs.add(size - BLOCK)  # 512-aligned, which is all the device needs
    return sorted(o for o in offs if lo <= o and o + BLOCK <= size)


class Prober:
    def __init__(self, dev: str, size: int, filler: int, log=None):
        self.dev, self.size, self.log = dev, size, log or (lambda m: None)
        self.filler = max(min(filler, size // 4) // BLOCK * BLOCK, BLOCK)
        self.nonce = os.urandom(8)
        self.buf = mmap.mmap(-1, BLOCK)
        self.write_mbps: float | None = None

    # I/O primitives (overridden by tests to simulate fake cards)
    def open(self) -> int:
        return open_dev(self.dev, os.O_RDWR)

    def close(self, fd: int) -> None:
        os.close(fd)

    def pwrite(self, fd: int, buf, off: int) -> None:
        os.pwritev(fd, [buf], off)

    def pread(self, fd: int, buf, off: int) -> None:
        os.preadv(fd, [buf], off)

    def sync(self, fd: int) -> None:
        os.fsync(fd)

    def _write(self, fd: int, offsets: list[int]) -> None:
        for off in random.sample(offsets, len(offsets)):
            self.buf.seek(0)
            self.buf.write(block_for(self.nonce, off))
            self.pwrite(fd, self.buf, off)
        self.sync(fd)

    def _flush(self, fd: int) -> None:
        """Overwrite [0, filler) - pushes earlier writes out of any cache. Timed."""
        chunk = CHUNK
        big = mmap.mmap(-1, chunk)
        big.write(os.urandom(chunk))
        start = time.perf_counter()
        done = 0
        while done < self.filler:
            n = min(chunk, self.filler - done)
            self.pwrite(fd, memoryview(big)[:n], done)
            done += n
        self.sync(fd)
        mbps = done / (time.perf_counter() - start) / 1e6
        self.write_mbps = mbps if self.write_mbps is None else self.write_mbps

    def _verify(self, fd: int, offsets: list[int]) -> dict[int, tuple[str, int | None]]:
        res = {}
        for off in random.sample(offsets, len(offsets)):
            self.pread(fd, self.buf, off)
            res[off] = classify(bytes(self.buf), self.nonce, off)
        return res

    def run(self) -> dict:
        fd = self.open()
        start = time.perf_counter()
        try:
            lo = self.filler
            offsets = sample_offsets(lo, self.size, SAMPLES, self.size)
            self.log(f"probe: writing {len(offsets)} tagged blocks across {self.size / 1e9:.1f} GB...")
            self._write(fd, offsets)
            self.log(f"probe: flushing cache with {self.filler >> 20} MiB (also the write-speed test)...")
            self._flush(fd)
            results = self._verify(fd, offsets)
            rounds = 1
            while True:
                good = [o for o, (s, _) in results.items() if s == "ok"]
                bad = [o for o, (s, _) in results.items() if s != "ok"]
                if not bad:
                    break
                first_bad = min(bad)
                last_good = max((o for o in good if o < first_bad), default=lo - BLOCK)
                if first_bad - last_good <= RESOLUTION or rounds >= 4:
                    break
                rounds += 1
                new = [o for o in sample_offsets(last_good + BLOCK, first_bad, REFINE_SAMPLES, self.size)
                       if o not in results]
                if not new:
                    break
                self.log(f"probe: refining boundary between {last_good / 1e9:.2f} and {first_bad / 1e9:.2f} GB...")
                self._write(fd, new)
                self._flush(fd)
                results.update(self._verify(fd, new))
        finally:
            self.close(fd)
        return summarize(results, self.size, lo, time.perf_counter() - start)


def summarize(results: dict, size: int, lo: int, elapsed: float) -> dict:
    bad = sorted(o for o, (s, _) in results.items() if s != "ok")
    out = {"samples": len(results), "bad": len(bad), "announced": size, "time": elapsed}
    if not bad:
        out["result"] = "good"
        out["usable"] = size
        return out
    first_bad = bad[0]
    good_below = [o for o, (s, _) in results.items() if s == "ok" and o < first_bad]
    out["usable"] = (max(good_below) + BLOCK) if good_below else 0
    aliases = [(o, other) for o, (s, other) in results.items() if s == "alias"]
    if out["usable"] <= lo:
        out["result"] = "damaged"
    elif aliases:
        out["result"] = "wraparound"
        out["aliases"] = aliases[:5]
    else:
        out["result"] = "limbo"
    out["first_bad"] = first_bad
    return out


TYPES = {
    "limbo": "writes past the real capacity are silently discarded",
    "wraparound": "addresses past the real capacity alias onto lower addresses, overwriting other data",
    "damaged": "even the low addresses lose data - the card is broken or tiny",
}


def analyze(res: dict) -> list[Finding]:
    gb = lambda b: f"{b / 1e9:.2f} GB"  # noqa: E731
    how = f"{res['samples']} tagged blocks across the whole card, cache flushed, read back ({res['time']:.0f} s)."
    if res["result"] == "good":
        return [Finding(CHECK, PASS, f"Built-in probe: the real thing - all {gb(res['announced'])} holds data",
                        how, evidence=res)]
    pct = res["usable"] / res["announced"]
    return [Finding(CHECK, FAIL,
                    f"COUNTERFEIT ({res['result']}): only ~{gb(res['usable'])} usable of {gb(res['announced'])} "
                    f"announced ({pct:.1%})",
                    f"{TYPES[res['result']]}.\n{res['bad']} of {res['samples']} samples failed; "
                    f"first failure at {gb(res['first_bad'])}.\n{how}", evidence=res)]
