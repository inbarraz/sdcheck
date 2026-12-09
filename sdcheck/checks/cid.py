"""CID register: who the card says made it.

Article section 'The registers': the fake reported name 'asdfg', manfid 0x05,
oemid 0x000c, serial 0x12. A genuine SanDisk reports SNxxx / 0x03 / 0x5344 and
a random-looking serial.
"""

from __future__ import annotations

import datetime as dt
import re

from sdcheck import manfid as M
from sdcheck.registers import decode_cid
from sdcheck.report import FAIL, INFO, PASS, SKIP, WARN, Finding

CHECK = "CID"

STANDARD_GB = (1, 2, 4, 8, 16, 32, 64, 128, 256, 400, 512, 1000, 1500, 2000)


def _int(s: str | None) -> int | None:
    try:
        return int(s, 16) if s else None
    except ValueError:
        return None


def analyze(facts: dict, today: dt.date | None = None) -> list[Finding]:
    if facts["kind"] != "mmc":
        return [Finding(CHECK, SKIP, "Card registers are hidden behind the USB card reader",
                        "USB readers do not pass CID/CSD through. Use a native SD slot (/dev/mmcblkN).")]
    today = today or dt.date.today()
    s = facts["sysfs"]
    out = []
    name = (s.get("name") or "").strip()
    manf, oem, serial = _int(s.get("manfid")), _int(s.get("oemid")), _int(s.get("serial"))
    oem_txt = M.oem_ascii(oem) if oem is not None else ""
    out.append(Finding(CHECK, INFO,
                       f"name={name!r} manfid=0x{manf:02x} oemid=0x{oem:04x}{f' ({oem_txt})' if oem_txt else ''} "
                       f"serial=0x{serial:08x} date={s.get('date')} hwrev={s.get('hwrev')} fwrev={s.get('fwrev')}",
                       evidence={"sysfs": s}))

    # Manufacturer / OEM
    maker = M.lookup(manf, oem)
    if maker and maker.knockoff:
        out.append(Finding(CHECK, FAIL, f"Manufacturer/OEM pair 0x{manf:02x}/0x{oem:04x} is a known counterfeit signature",
                           f"Seen on: {maker.brands}."))
    elif manf in M.STRICT_OEM and oem != M.STRICT_OEM[manf]:
        want = M.STRICT_OEM[manf]
        out.append(Finding(CHECK, FAIL, f"Claims manufacturer 0x{manf:02x} but OEM ID 0x{oem:04x} does not match",
                           f"Genuine cards from this maker use OEM ID 0x{want:04x} ({M.oem_ascii(want)})."))
    elif maker:
        out.append(Finding(CHECK, PASS, f"Manufacturer: {maker.name} (brands: {maker.brands})"))
    elif M.manfid_known(manf):
        out.append(Finding(CHECK, WARN, f"Manufacturer 0x{manf:02x} known, but with an unusual OEM ID 0x{oem:04x}"))
    else:
        out.append(Finding(CHECK, WARN, f"Unknown manufacturer ID 0x{manf:02x}",
                           "Not in the survey list at bahjeez.com/sd-card-manufacturer-ids - common for no-name and fake cards."))

    # Product name
    if name.lower() in M.FAKE_NAMES:
        out.append(Finding(CHECK, FAIL, f"Product name {name!r} is a known fake-card name",
                           "The article's counterfeit used 'asdfg' (keyboard home row)."))
    elif name.lower() in M.GENERIC_NAMES or not re.fullmatch(r"[\x21-\x7e ]{1,5}", name):
        out.append(Finding(CHECK, WARN, f"Product name {name!r} is a placeholder / not meaningful"))
    else:
        named = _capacity_in_name(name)
        size = facts.get("size_bytes")
        if named and size:
            ratio = size / (named * 1e9)
            if not 0.85 <= ratio <= 1.05:
                out.append(Finding(CHECK, WARN, f"Product name {name!r} suggests {named} GB, but card reports {size / 1e9:.1f} GB",
                                   "Fakes often keep the CID of the small card they really are, or copy a real card's CID."))
            else:
                out.append(Finding(CHECK, PASS, f"Product name {name!r} matches the reported capacity"))

    # Serial number
    if serial is not None and serial < 0x10000:
        out.append(Finding(CHECK, WARN, f"Serial number 0x{serial:08x} is implausibly small",
                           "Genuine cards carry random-looking 32-bit serials (e.g. 0x1630db5a); the article's fake had 0x12."))

    # Manufacturing date
    m = re.fullmatch(r"(\d+)/(\d+)", s.get("date") or "")
    if m:
        month, year = int(m.group(1)), int(m.group(2))
        if (year, month) > (today.year, today.month):
            out.append(Finding(CHECK, FAIL, f"Manufacturing date {month:02d}/{year} is in the future"))
        elif month == 0 or year <= 2000:
            out.append(Finding(CHECK, WARN, f"Manufacturing date {s.get('date')} looks unset"))
        elif (facts.get("size_bytes") or 0) > 32 * 2**30 and year < 2009:
            out.append(Finding(CHECK, WARN, f"SDXC-size card dated {year}, before SDXC existed (2009)"))

    # CRC of the raw CID (some hosts strip it; then it reads as 0)
    raw = (facts.get("raw") or {}).get("cid")
    if raw and len(raw) == 32:
        d = decode_cid(raw)
        if d["crc_stored"] == 0:
            out.append(Finding(CHECK, INFO, "CID checksum not available (this host strips the CRC)"))
        elif d["crc_stored"] != d["crc_calc"]:
            out.append(Finding(CHECK, WARN, f"CID checksum mismatch (stored 0x{d['crc_stored']:02x}, computed 0x{d['crc_calc']:02x})",
                               "The card's firmware produced a CID with a wrong CRC7 - sloppy or edited CID."))
        else:
            out.append(Finding(CHECK, PASS, "CID checksum (CRC7) is valid"))
    return out


def _capacity_in_name(name: str) -> int | None:
    m = re.search(r"(\d{1,4})(G|T)?", name)
    if not m:
        return None
    n = int(m.group(1)) * (1000 if m.group(2) == "T" else 1)
    return n if n in STANDARD_GB else None
