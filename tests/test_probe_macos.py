import plistlib
import unittest
from pathlib import Path

from sdcheck.checks import bus, capacity, cid, probe
from sdcheck.platform_macos import slot_to_facts
from sdcheck.report import FAIL, PASS, WARN

FIX = Path(__file__).parent / "fixtures"
GB = 10**9


class FakeCard(probe.Prober):
    """In-memory card: `real` bytes of flash; beyond that 'limbo' drops writes,
    'wrap' aliases address modulo `real`."""

    def __init__(self, announced, real, mode, filler=64 << 20):
        super().__init__("mem", announced, filler)
        self.real, self.mode, self.store = real, mode, {}

    def open(self):
        return 0

    def close(self, fd):
        pass

    def sync(self, fd):
        pass

    def _phys(self, off):
        if off + len(b"x") <= self.real:
            return off
        return off % self.real if self.mode == "wrap" else None

    def pwrite(self, fd, buf, off):
        data = bytes(buf)
        # store per 4 KiB block; big filler writes are split
        for i in range(0, len(data), probe.BLOCK):
            p = self._phys(off + i)
            if p is not None:
                self.store[p] = data[i:i + probe.BLOCK]

    def pread(self, fd, buf, off):
        p = self._phys(off)
        data = self.store.get(p, b"\0" * probe.BLOCK) if p is not None else b"\0" * probe.BLOCK
        buf.seek(0)
        buf.write(data)


class Probe(unittest.TestCase):
    def test_genuine(self):
        res = FakeCard(64 * GB, 64 * GB, "good").run()
        self.assertEqual(res["result"], "good")
        self.assertEqual(probe.analyze(res)[0].severity, PASS)

    def test_limbo_like_the_article(self):
        # announced 1000 GiB, real ~32 GB (f3: 67060736 blocks)
        res = FakeCard(1000 * 2**30, 67060736 * 512, "limbo").run()
        self.assertEqual(res["result"], "limbo")
        self.assertLess(abs(res["usable"] - 67060736 * 512), probe.RESOLUTION)
        f = probe.analyze(res)[0]
        self.assertEqual(f.severity, FAIL)
        self.assertIn("34.", f.title)  # ~34.3 GB usable

    def test_wraparound(self):
        res = FakeCard(256 * GB, 16 * 2**30, "wrap").run()
        self.assertIn(res["result"], ("wraparound", "limbo"))
        self.assertLess(abs(res["usable"] - 16 * 2**30), probe.RESOLUTION + probe.BLOCK)

    def test_classify(self):
        n = b"12345678"
        self.assertEqual(probe.classify(probe.block_for(n, 8192), n, 8192), ("ok", None))
        self.assertEqual(probe.classify(probe.block_for(n, 4096), n, 8192), ("alias", 4096))
        self.assertEqual(probe.classify(b"\0" * probe.BLOCK, n, 8192), ("lost", None))


class MacOS(unittest.TestCase):
    def setUp(self):
        slot = plistlib.loads((FIX / "macos_sc16g_ioreg.plist").read_bytes())[0]
        self.facts = slot_to_facts(slot)
        self.facts.update(kind="mmc", size_bytes=31116288 * 512, raw={}, lsblk=[], dev="/dev/disk8")

    def test_cid_fields(self):
        s = self.facts["sysfs"]
        self.assertEqual((s["name"], s["manfid"], s["oemid"], s["serial"], s["date"]),
                         ("SC16G", "0x000003", "0x5344", "0xdc6412b8", "08/2018"))
        self.assertEqual(self.facts["ssr"]["speed_class"], 10)

    def test_checks_pass(self):
        f = bus.analyze(self.facts, self.facts["ssr"], None, True) + cid.analyze(self.facts) + \
            capacity.analyze(self.facts, None)
        self.assertFalse({x.severity for x in f} & {WARN, FAIL}, [x.title for x in f])
        self.assertTrue(any("SDR104 at 200 MHz" in x.title for x in f))


if __name__ == "__main__":
    unittest.main()
