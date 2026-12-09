"""Decoders for the raw SD registers exposed by Linux (CID, CSD, SCR, SSR).

Bit positions follow the SD Physical Layer Simplified Specification.
"""

from __future__ import annotations


def _bits(value: int, hi: int, lo: int) -> int:
    return (value >> lo) & ((1 << (hi - lo + 1)) - 1)


def crc7(data: bytes) -> int:
    crc = 0
    for byte in data:
        for i in range(8):
            bit = (byte >> (7 - i)) & 1
            top = (crc >> 6) & 1
            crc = (crc << 1) & 0x7F
            if bit ^ top:
                crc ^= 0x09
    return crc


def decode_cid(hexstr: str) -> dict:
    raw = bytes.fromhex(hexstr.strip())
    v = int.from_bytes(raw, "big")
    stored_crc = _bits(v, 7, 1)
    return {
        "manfid": _bits(v, 127, 120),
        "oemid": _bits(v, 119, 104),
        "name": raw[3:8].decode("ascii", "replace"),
        "hwrev": _bits(v, 63, 60),
        "fwrev": _bits(v, 59, 56),
        "serial": _bits(v, 55, 24),
        "year": 2000 + _bits(v, 19, 12),
        "month": _bits(v, 11, 8),
        "crc_stored": stored_crc,
        "crc_calc": crc7(raw[:15]),
    }


def decode_csd(hexstr: str) -> dict:
    v = int(hexstr.strip(), 16)
    structure = _bits(v, 127, 126)
    out = {"structure": structure, "version": structure + 1,
           "tran_speed": _bits(v, 103, 96), "ccc": _bits(v, 95, 84)}
    if structure == 0:
        c_size = _bits(v, 73, 62)
        mult = _bits(v, 49, 47)
        bl_len = _bits(v, 83, 80)
        out["capacity"] = (c_size + 1) * (1 << (mult + 2)) * (1 << bl_len)
    elif structure == 1:
        out["capacity"] = (_bits(v, 69, 48) + 1) * 512 * 1024
    elif structure == 2:
        out["capacity"] = (_bits(v, 75, 48) + 1) * 512 * 1024
    else:
        out["capacity"] = None
    # TRAN_SPEED 0x32 = 25 MHz (default), 0x5A = 50 MHz (high speed), 0x0B/0x2B = 100/200 Mbit/s
    return out


_SD_SECURITY = {0: "none", 1: "not used", 2: "SDSC (v1.01)", 3: "SDHC (v2.00)", 4: "SDXC (v3.xx)"}


def decode_scr(hexstr: str) -> dict:
    v = int(hexstr.strip(), 16)
    spec, spec3, spec4, specx = _bits(v, 59, 56), _bits(v, 47, 47), _bits(v, 42, 42), _bits(v, 41, 38)
    if spec == 0:
        version = "1.0x"
    elif spec == 1:
        version = "1.10"
    elif specx:
        version = {1: "5.xx", 2: "6.xx", 3: "7.xx", 4: "8.xx", 5: "9.xx"}.get(specx, f"X{specx}")
    elif spec4:
        version = "4.xx"
    elif spec3:
        version = "3.0x"
    else:
        version = "2.00"
    security = _bits(v, 54, 52)
    return {
        "sd_spec": version,
        "security": security,
        "security_name": _SD_SECURITY.get(security, f"reserved ({security})"),
        "bus_widths": _bits(v, 51, 48),
    }


_SPEED_CLASS = {0: 0, 1: 2, 2: 4, 3: 6, 4: 10}
_AU = {0: 0, 1: 16 << 10, 2: 32 << 10, 3: 64 << 10, 4: 128 << 10, 5: 256 << 10, 6: 512 << 10,
       7: 1 << 20, 8: 2 << 20, 9: 4 << 20, 0xA: 8 << 20, 0xB: 12 << 20, 0xC: 16 << 20,
       0xD: 24 << 20, 0xE: 32 << 20, 0xF: 64 << 20}


def decode_ssr(hexstr: str) -> dict:
    v = int(hexstr.strip(), 16)
    return {
        "protected_area": _bits(v, 479, 448),
        "speed_class": _SPEED_CLASS.get(_bits(v, 447, 440)),
        "au_size": _AU.get(_bits(v, 431, 428)),
        "uhs_grade": _bits(v, 399, 396),
        "video_class": _bits(v, 391, 384),
        "app_class": _bits(v, 339, 336),
    }


def min_write_mbps(ssr: dict) -> tuple[int, str]:
    """Highest sequential-write promise (MB/s) made by the SSR speed grades."""
    claims = []
    if ssr.get("speed_class"):
        claims.append((ssr["speed_class"], f"Class {ssr['speed_class']}"))
    if ssr.get("uhs_grade"):
        claims.append(({1: 10, 3: 30}.get(ssr["uhs_grade"], 0), f"U{ssr['uhs_grade']}"))
    if ssr.get("video_class"):
        claims.append((ssr["video_class"], f"V{ssr['video_class']}"))
    return max(claims, default=(0, "none"))
