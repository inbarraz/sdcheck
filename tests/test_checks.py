import datetime as dt
import unittest
from pathlib import Path

from sdcheck.checks import bus, capacity, cid, f3, speed
from sdcheck.platform_linux import parse_ios
from sdcheck.registers import decode_cid, decode_csd, decode_scr, decode_ssr, min_write_mbps
from sdcheck.report import FAIL, PASS, WARN, Report

FIX = Path(__file__).parent / "fixtures"
TODAY = dt.date(2026, 12, 9)


def fixture(name):
    return (FIX / name).read_text()


# The article's counterfeit "SanDisk 1 TB" card.
FAKE = {
    "kind": "mmc", "dev": "/dev/mmcblk0", "size_bytes": 2097152000 * 512, "lsblk": [],
    "sysfs": {"name": "asdfg", "manfid": "0x000005", "oemid": "0x000c", "serial": "0x00000012",
              "date": "01/2025", "fwrev": "0x2", "hwrev": "0x2", "type": "SD"},
    # CSD v2 with C_SIZE = 1000 GiB / 512 KiB - 1 (the forged capacity)
    "raw": {"csd": f"{(1 << 126) | ((2047999) << 48):032x}"},
    "ios": parse_ios(fixture("fake_ios.txt")),
    "dmesg": "[9845538.297819] mmc0: new high speed SDXC card at address 0001",
}

# The article's genuine SanDisk Extreme 128 GB.
GENUINE_128 = {
    "kind": "mmc", "dev": "/dev/mmcblk0", "size_bytes": 249737216 * 512, "lsblk": [],
    "sysfs": {"name": "SN128", "manfid": "0x000003", "oemid": "0x5344", "serial": "0x1630db5a",
              "date": "07/2021", "fwrev": "0x0", "hwrev": "0x8", "type": "SD"},
    "raw": {},
    "ios": parse_ios(fixture("genuine_ios.txt")),
    "dmesg": "[9836672.621042] mmc0: new UHS-I speed SDR104 SDXC card at address aaaa",
}

# Real SanDisk 16 GB card read on the Dell (Realtek rtsx host).
DELL_SC16G = {
    "kind": "mmc", "dev": "/dev/mmcblk0", "size_bytes": 31116288 * 512, "lsblk": [],
    "sysfs": {"name": "SC16G", "manfid": "0x000003", "oemid": "0x5344", "serial": "0xdc6412b8",
              "date": "08/2018", "fwrev": "0x0", "hwrev": "0x8", "type": "SD"},
    "raw": {"cid": "035344534331364780dc6412b8012801", "csd": "400e00325b59000076b27f800a404001",
            "scr": "0235844300000000",
            "ssr": "0000000004000000040090000f050a00" + "0" * 96},
    "ios": None,
}


def sev(findings):
    return {f.severity for f in findings}


class Registers(unittest.TestCase):
    def test_cid_decode_matches_sysfs(self):
        d = decode_cid(DELL_SC16G["raw"]["cid"])
        self.assertEqual((d["manfid"], d["oemid"], d["name"], d["serial"]), (3, 0x5344, "SC16G", 0xDC6412B8))
        self.assertEqual((d["month"], d["year"]), (8, 2018))

    def test_cid_crc(self):
        # Sample with an intact CRC (reported on bahjeez.com by a reader of the survey).
        d = decode_cid("c44254534441424310aa0007340196e1")
        self.assertEqual(d["crc_stored"], d["crc_calc"])

    def test_csd_capacity(self):
        self.assertEqual(decode_csd(DELL_SC16G["raw"]["csd"])["capacity"], DELL_SC16G["size_bytes"])
        self.assertEqual(decode_csd(FAKE["raw"]["csd"])["capacity"], FAKE["size_bytes"])

    def test_scr_ssr(self):
        scr = decode_scr(DELL_SC16G["raw"]["scr"])
        self.assertEqual((scr["sd_spec"], scr["security"]), ("5.xx", 3))
        ssr = decode_ssr(DELL_SC16G["raw"]["ssr"])
        self.assertEqual((ssr["speed_class"], ssr["au_size"], ssr["protected_area"]), (10, 4 << 20, 64 << 20))
        self.assertEqual(min_write_mbps(ssr), (10, "Class 10"))


class Bus(unittest.TestCase):
    def test_fake_high_speed_with_uhs_claim(self):
        f = bus.analyze(FAKE, None, claimed_speed=120, is_root=True)
        self.assertIn(WARN, sev(f))
        self.assertAlmostEqual(bus.bus_ceiling_mbps(FAKE["ios"]), 25)

    def test_genuine_uhs(self):
        f = bus.analyze(GENUINE_128, None, claimed_speed=None, is_root=True)
        self.assertIn(PASS, sev(f))
        self.assertNotIn(WARN, sev(f))

    def test_dmesg_fallback(self):
        f = bus.analyze(dict(FAKE, ios=None), None, claimed_speed=120, is_root=False)
        self.assertIn(WARN, sev(f))


class Cid(unittest.TestCase):
    def test_fake(self):
        f = cid.analyze(FAKE, today=TODAY)
        titles = " | ".join(x.title for x in f if x.severity == FAIL)
        self.assertIn("known counterfeit signature", titles)
        self.assertIn("asdfg", titles)
        self.assertTrue(any("implausibly small" in x.title for x in f))

    def test_genuine(self):
        for card in (GENUINE_128, DELL_SC16G):
            self.assertFalse(sev(cid.analyze(card, today=TODAY)) & {WARN, FAIL}, card["sysfs"]["name"])

    def test_oem_mismatch(self):
        card = dict(GENUINE_128, sysfs=dict(GENUINE_128["sysfs"], oemid="0x1234"))
        self.assertIn(FAIL, sev(cid.analyze(card, today=TODAY)))

    def test_future_date(self):
        card = dict(GENUINE_128, sysfs=dict(GENUINE_128["sysfs"], date="05/2031"))
        self.assertIn(FAIL, sev(cid.analyze(card, today=TODAY)))

    def test_name_capacity_mismatch(self):
        card = dict(GENUINE_128, size_bytes=FAKE["size_bytes"])
        self.assertIn(WARN, sev(cid.analyze(card, today=TODAY)))

    def test_usb_reader_skips(self):
        self.assertEqual(sev(cid.analyze({"kind": "usb"})), {"SKIP"})


class Capacity(unittest.TestCase):
    def test_fake_overreports(self):
        f = capacity.analyze(FAKE, claimed_bytes=10**12)
        warns = [x.title for x in f if x.severity == WARN]
        self.assertTrue(any("more than a full decimal 1000 GB" in t for t in warns))
        self.assertTrue(any("exact round 1000 GiB" in t for t in warns))

    def test_genuine(self):
        for card in (GENUINE_128, DELL_SC16G):
            self.assertNotIn(WARN, sev(capacity.analyze(card, None)))

    def test_sdxc_with_sdhc_security(self):
        card = dict(FAKE, raw=dict(FAKE["raw"], scr="0235844300000000"))
        self.assertTrue(any("SDHC-era" in x.title for x in capacity.analyze(card, None)))


class F3(unittest.TestCase):
    def test_limbo(self):
        out = fixture("fake_f3probe.txt")
        res = f3.parse(out)
        self.assertEqual((res["result"], res["type"]), ("counterfeit", "limbo"))
        self.assertEqual((res["usable_blocks"], res["announced_blocks"]), (67060736, 2097152000))
        self.assertEqual(res["fix"], "f3fix --last-sec=67060735 /dev/mmcblk0")
        self.assertEqual(sev(f3.analyze(res, out)), {FAIL})

    def test_real_thing(self):
        out = fixture("genuine_f3probe.txt")
        res = f3.parse(out)
        self.assertEqual(res["result"], "good")
        self.assertEqual(sev(f3.analyze(res, out)), {PASS})


class Speed(unittest.TestCase):
    def test_write_below_rating(self):
        ssr = decode_ssr(DELL_SC16G["raw"]["ssr"])
        f = speed.analyze(80.0, 4.0, 104, ssr, None, (1 << 28, 1 << 28))
        self.assertIn(WARN, sev(f))

    def test_read_below_claim(self):
        f = speed.analyze(22.0, None, 25, None, 120, (1 << 28, 1 << 28))
        self.assertIn(WARN, sev(f))


class Verdict(unittest.TestCase):
    def _report(self, card, f3_fixture, claimed_speed=None):
        r = Report(card["dev"])
        r.add(bus.analyze(card, None, claimed_speed, True))
        r.add(cid.analyze(card, today=TODAY))
        r.add(capacity.analyze(card, None))
        out = fixture(f3_fixture)
        r.add(f3.analyze(f3.parse(out), out))
        return r.verdict()[0]

    def test_fake_is_counterfeit(self):
        self.assertEqual(self._report(FAKE, "fake_f3probe.txt", 120), "COUNTERFEIT")

    def test_genuine(self):
        self.assertEqual(self._report(GENUINE_128, "genuine_f3probe.txt"), "GENUINE-LOOKING")

    def test_fake_without_f3_is_likely(self):
        r = Report("x")
        r.add(cid.analyze(FAKE, today=TODAY))
        self.assertEqual(r.verdict()[0], "LIKELY COUNTERFEIT")


if __name__ == "__main__":
    unittest.main()
