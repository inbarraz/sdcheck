"""Bus negotiation: what speed mode the card actually agreed to with the host.

Article section 'Poking the Card Lightly': a fake 'UHS-I 120 MB/s' card came up
as 'high speed' at 50 MHz / 3.3 V (25 MB/s ceiling); a genuine one as
'UHS-I SDR104' at ~200 MHz / 1.8 V.
"""

from __future__ import annotations

import re

from sdcheck.report import INFO, PASS, SKIP, WARN, Finding

CHECK = "Bus"

TIMING = {0: "legacy", 1: "mmc high-speed", 2: "sd high-speed", 3: "sd uhs SDR12", 4: "sd uhs SDR25",
          5: "sd uhs SDR50", 6: "sd uhs SDR104", 7: "sd uhs DDR50"}
UHS_TIMINGS = {3, 4, 5, 6, 7}
WIDTH_BITS = {0: 1, 2: 4, 3: 8}


def bus_ceiling_mbps(ios: dict) -> float | None:
    """Theoretical transfer ceiling in MB/s from clock and bus width."""
    clock = ios.get("actual clock", ios.get("clock", (0, "")))[0]
    width = WIDTH_BITS.get(ios.get("bus width", (0, ""))[0], 1)
    if not clock:
        return None
    mbps = clock * width / 8 / 1e6
    if ios.get("timing spec", (0, ""))[0] == 7:  # DDR
        mbps *= 2
    return mbps


def claims_uhs(ssr: dict | None, claimed_speed: float | None) -> str | None:
    if claimed_speed and claimed_speed > 25:
        return f"packaging claims {claimed_speed:g} MB/s"
    if ssr and (ssr.get("uhs_grade") or ssr.get("video_class", 0) >= 30):
        return f"card's own SSR claims U{ssr['uhs_grade']}" + (f"/V{ssr['video_class']}" if ssr.get("video_class") else "")
    return None


def analyze(facts: dict, ssr: dict | None, claimed_speed: float | None, is_root: bool) -> list[Finding]:
    if facts["kind"] != "mmc":
        return [Finding(CHECK, SKIP, "Bus mode not visible through a USB card reader",
                        "Use a native SD slot (shows up as /dev/mmcblkN) to see the negotiated bus mode.")]
    out = []
    dmesg = facts.get("dmesg")
    if dmesg:
        label = "Host" if facts.get("platform") == "macos" else "Kernel"
        out.append(Finding(CHECK, INFO, f"{label}: " + re.sub(r"^\[[^\]]*\]\s*", "", dmesg)))

    ios = facts.get("ios")
    if ios is None:
        why = "needs root (run with sudo)" if not is_root else "debugfs not mounted/readable (mount -t debugfs none /sys/kernel/debug)"
        out.append(Finding(CHECK, SKIP, f"Cannot read bus state from debugfs: {why}"))
        if dmesg:
            out.extend(_from_dmesg(dmesg, ssr, claimed_speed))
        return out
    if ios.get("power mode", (0,))[0] == 0 or not ios.get("clock", (0,))[0]:
        out.append(Finding(CHECK, SKIP, "Card was powered down when the bus state was read",
                           "The host suspends idle cards; reading the device first normally wakes it."))
        return out

    timing = ios.get("timing spec", (0, ""))[0]
    clock = ios.get("actual clock", ios.get("clock"))[0]
    volt = ios.get("signal voltage", (0, ""))[1]
    ceiling = bus_ceiling_mbps(ios)
    desc = (f"{TIMING.get(timing, timing)} at {clock / 1e6:.0f} MHz, "
            f"{WIDTH_BITS.get(ios.get('bus width', (0,))[0], '?')}-bit, {volt}; "
            f"bus ceiling ~{ceiling:.0f} MB/s")
    claim = claims_uhs(ssr, claimed_speed)
    if timing in UHS_TIMINGS:
        out.append(Finding(CHECK, PASS, f"Negotiated UHS-I: {desc}", evidence={"ios": ios}))
    elif claim:
        out.append(Finding(
            CHECK, WARN, f"Only {desc}, but {claim}",
            "A real UHS-I card switches to 1.8 V signalling and SDR50/SDR104 on a capable host. "
            "Staying at 'sd high-speed' caps it at ~25 MB/s - the article's fake did exactly this.\n"
            "(If this host/reader does not support UHS-I at all, this finding is not meaningful.)",
            evidence={"ios": ios}))
    else:
        out.append(Finding(CHECK, INFO, f"Negotiated {desc}",
                           "Not a UHS-I card (or not negotiated). Fine if the card is not sold as UHS-I.",
                           evidence={"ios": ios}))
    return out


def _from_dmesg(line: str, ssr, claimed_speed) -> list[Finding]:
    m = re.search(r"new (.*?) (SD\w*) card", line)
    if not m:
        return []
    mode = m.group(1)
    claim = claims_uhs(ssr, claimed_speed)
    if "UHS" in mode:
        return [Finding(CHECK, PASS, f"Kernel reports a {mode} card")]
    if claim:
        return [Finding(CHECK, WARN, f"Kernel reports only '{mode}' (<= 25 MB/s), but {claim}")]
    return []

