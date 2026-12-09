"""Known SD card manufacturer / OEM ID pairs.

Source: Matt Cole's SD card survey, https://www.bahjeez.com/sd-card-manufacturer-ids/
(the reference cited by the Crow Solutions article), plus the Linux kernel's
well-known IDs. `knockoff` marks pairs that the survey has only seen on fake or
no-name cards.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Maker:
    name: str
    brands: str
    knockoff: bool = False


# (manfid, oemid) -> Maker.  oemid None = any OEM ID for that manufacturer.
KNOWN: dict[tuple[int, int | None], Maker] = {
    (0x00, 0x0000): Maker("unassigned", "generic fakes hiding their origin", True),
    (0x00, 0x3000): Maker("unassigned", "Auotkn", True),
    (0x00, 0x3432): Maker("unassigned", "AUGAOKE, Gigastone, Patriot, knock-off 'Sony'", True),
    (0x01, None): Maker("Panasonic", "Panasonic"),
    (0x02, 0x544D): Maker("Kioxia (Toshiba)", "Kioxia, Toshiba"),
    (0x03, 0x5344): Maker("SanDisk", "SanDisk, WD"),
    (0x05, 0x000C): Maker("unknown", "knock-off 'Lenovo', 'Sansumg', 'Sony' (the article's fake 1 TB card)", True),
    (0x09, 0x4150): Maker("ATP", "ATP"),
    (0x12, 0x3456): Maker("unknown", "Patriot, Gigastone"),
    (0x1B, 0x534D): Maker("Samsung", "Samsung"),
    (0x1D, 0x4144): Maker("ADATA", "ADATA"),
    (0x27, 0x5048): Maker("Phison", "Delkin, HP, Integral, Kingston, Lexar, onn., PNY"),
    (0x28, 0x4245): Maker("Lexar", "Lexar (pre-Longsys)"),
    (0x45, 0x2D42): Maker("TEAMGROUP", "TEAMGROUP"),
    (0x56, 0x3456): Maker("unknown", "SanDian", True),
    (0x56, 0x5344): Maker("unknown", "Auotkn, Philips, QEEDNS, SanDian", True),
    (0x6F, 0x0303): Maker("STMicroelectronics", "Hiksemi, HP, Kodak, Lenovo, Netac, XrayDisk"),
    (0x74, 0x4A60): Maker("Transcend", "Gigastone, Transcend"),
    (0x89, 0x0303): Maker("unknown", "Netac, ORICO"),
    (0x9F, 0x5449): Maker("unknown", "Kingston, Silicon Power, Verbatim, Kodak"),
    (0xAD, 0x4C53): Maker("Longsys", "Lexar (post-Longsys), Amazon Basics, Raspberry Pi"),
    (0xC4, 0x4254): Maker("unknown", "KOOTION"),
    (0xC9, 0x4D60): Maker("unknown", "Kodak"),
    (0xDF, 0x2306): Maker("unknown", "Lenovo"),
    (0xF2, 0x2345): Maker("unknown", "MK"),
    (0xFE, 0x3432): Maker("Numonyx (per kernel)", "ALUNX, Bekit, HP, ORICO, TEAMGROUP, knock-off 'SanDisk'", True),
    (0xFF, 0x5678): Maker("unknown", "Lenovo"),
}

# Manufacturers whose genuine cards always use one specific OEM ID.
STRICT_OEM = {0x02: 0x544D, 0x03: 0x5344, 0x1B: 0x534D}

# Product names seen on known fakes (asdfg = keyboard home row, per the article).
FAKE_NAMES = {"asdfg"}
# Made-up placeholder names used by no-name vendors (not proof of a fake by itself).
GENERIC_NAMES = {"sdabc", "00000", "sd", "app sd", "card"}


def lookup(manfid: int, oemid: int) -> Maker | None:
    return KNOWN.get((manfid, oemid)) or KNOWN.get((manfid, None))


def manfid_known(manfid: int) -> bool:
    return any(m == manfid for m, _ in KNOWN)


def oem_ascii(oemid: int) -> str:
    b = oemid.to_bytes(2, "big")
    return b.decode("ascii") if all(0x20 <= c < 0x7F for c in b) else ""
