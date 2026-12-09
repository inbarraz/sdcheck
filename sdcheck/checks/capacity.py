"""Reported capacity sanity ('face value').

Article: the fake reported exactly 1000 GiB (1,073,741,824,000 bytes) - more
than a genuine 1 TB card, which is ~1,000,000,000,000 bytes minus a little.
"""

from __future__ import annotations

import math

from sdcheck.registers import decode_csd, decode_scr, decode_ssr
from sdcheck.report import INFO, PASS, WARN, Finding

CHECK = "Reported capacity"

STANDARD_GB = (1, 2, 4, 8, 16, 32, 64, 128, 256, 400, 512, 1000, 1500, 2000)
GiB = 2**30


def nominal_gb(size_bytes: int) -> int:
    """Nearest marketed size (decimal GB) on a log scale."""
    gb = size_bytes / 1e9
    return min(STANDARD_GB, key=lambda s: abs(math.log(gb / s)))


def fmt(size: int) -> str:
    return f"{size:,} bytes = {size / 1e9:.2f} GB = {size / GiB:.2f} GiB"


def analyze(facts: dict, claimed_bytes: int | None) -> list[Finding]:
    size = facts.get("size_bytes")
    out = []
    if not size:
        return [Finding(CHECK, WARN, "Device reports zero size (no card inserted?)")]
    out.append(Finding(CHECK, INFO, f"Card announces {fmt(size)}", evidence={"lsblk": facts.get("lsblk")}))

    nominal = nominal_gb(size)
    ratio = size / (nominal * 1e9)
    if ratio > 1.0:
        out.append(Finding(CHECK, WARN,
                           f"Announces more than a full decimal {nominal} GB ({ratio:.1%} of it)",
                           "Genuine cards are marketed in decimal GB and always report slightly LESS "
                           "(the article's fake reported 1000 GiB for a '1 TB' card)."))
    elif ratio < 0.88:
        out.append(Finding(CHECK, INFO, f"Unusually small for a {nominal} GB card ({ratio:.1%})"))
    else:
        out.append(Finding(CHECK, PASS, f"Looks like a normal {nominal} GB card ({ratio:.1%} of decimal {nominal} GB)"))

    if size % GiB == 0 and size >= 64 * GiB:
        out.append(Finding(CHECK, WARN, f"Size is an exact round {size // GiB} GiB",
                           "Real flash geometry rarely lands on a round binary number; a forged CSD often does."))

    if claimed_bytes:
        r = size / claimed_bytes
        if r > 1.0 or r < 0.9:
            out.append(Finding(CHECK, WARN, f"Announced size is {r:.1%} of the claimed {claimed_bytes / 1e9:g} GB on the package"))
        else:
            out.append(Finding(CHECK, PASS, f"Announced size matches the claimed {claimed_bytes / 1e9:g} GB"))

    raw = facts.get("raw") or {}
    if raw.get("csd"):
        csd = decode_csd(raw["csd"])
        cls = "SDSC" if csd["structure"] == 0 else ("SDHC" if (csd["capacity"] or 0) <= 32 * GiB else "SDXC")
        if csd["structure"] == 2:
            cls = "SDUC"
        out.append(Finding(CHECK, INFO, f"CSD v{csd['version']}: {cls}, {csd['capacity']:,} bytes"))
        if csd["capacity"] and abs(csd["capacity"] - size) > 1 << 20:
            out.append(Finding(CHECK, WARN, "CSD capacity differs from the block device size"))
        if raw.get("scr"):
            scr = decode_scr(raw["scr"])
            out.append(Finding(CHECK, INFO, f"SCR: SD spec {scr['sd_spec']}, security {scr['security_name']}"))
            if cls == "SDXC" and scr["security"] == 3:
                out.append(Finding(CHECK, WARN, "SDXC capacity, but SCR declares SDHC-era (v2.00) security",
                                   "A genuine SDXC card declares SDXC security (v3.xx). The capacity register was likely "
                                   "reprogrammed on a smaller SDHC card."))
            if cls == "SDHC" and scr["security"] == 4:
                out.append(Finding(CHECK, INFO, "SDHC capacity with SDXC security version (unusual but harmless)"))
        if raw.get("ssr"):
            ssr = decode_ssr(raw["ssr"])
            if ssr["protected_area"]:
                out.append(Finding(CHECK, INFO, f"Protected (secure) area: {ssr['protected_area'] / 2**20:.0f} MiB, not included above"))
    return out
