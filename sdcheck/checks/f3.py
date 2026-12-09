"""Real capacity ('the assay') via f3probe from https://github.com/AltraMayor/f3."""

from __future__ import annotations

import re
import shutil
import subprocess

from sdcheck.report import FAIL, PASS, SKIP, WARN, Finding

CHECK = "Real capacity"

TYPES = {
    "limbo": "writes past the real capacity are silently discarded",
    "wraparound": "addresses past the real capacity wrap around and overwrite the start of the card",
    "chain": "the card is several wraparound regions chained together",
    "damaged": "the card is broken - even small writes fail",
}


def run(dev: str, destructive: bool = True) -> tuple[int, str]:
    cmd = ["f3probe", "--time-ops"] + (["--destructive"] if destructive else []) + [dev]
    p = subprocess.run(cmd, capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def available() -> bool:
    return shutil.which("f3probe") is not None


def parse(output: str) -> dict:
    res: dict = {}
    if m := re.search(r"Good news: .* is the real thing", output):
        res["result"] = "good"
    elif m := re.search(r"Bad news: .* is a counterfeit of type (\w+)", output):
        res["result"] = "counterfeit"
        res["type"] = m.group(1)
    elif re.search(r"Bad news: .* is damaged", output):
        res["result"] = "counterfeit"
        res["type"] = "damaged"
    for key, label in (("usable", r"\*Usable\* size"), ("announced", r"Announced size"), ("module", r"Module")):
        if m := re.search(label + r":\s*([\d.]+ \S+)(?: \((\d+) blocks\))?", output):
            res[key] = m.group(1)
            if m.group(2):
                res[key + "_blocks"] = int(m.group(2))
    if m := re.search(r"Physical block size:\s*([\d.]+ \S+)", output):
        res["block_size"] = m.group(1)
    if m := re.search(r"(f3fix --last-sec=\d+ \S+)", output):
        res["fix"] = m.group(1)
    if m := re.search(r"Probe time:\s*(.+)", output):
        res["time"] = m.group(1).strip()
    if m := re.search(r"Approximate cache size:\s*([\d.]+ \S+)", output):
        res["cache"] = m.group(1)
    return res


def analyze(res: dict, output: str) -> list[Finding]:
    if "result" not in res:
        return [Finding(CHECK, WARN, "Could not interpret f3probe output", output[-1500:])]
    if res["result"] == "good":
        return [Finding(CHECK, PASS, f"f3probe: the real thing - all {res.get('usable', '?')} is usable",
                        f"Probe time {res.get('time', '?')}.", evidence=res)]
    usable, announced = res.get("usable_blocks"), res.get("announced_blocks")
    pct = f" ({usable / announced:.1%} of what it announces)" if usable and announced else ""
    detail = f"Type '{res['type']}': {TYPES.get(res['type'], 'see f3 documentation')}."
    if res.get("module"):
        detail += f"\nf3 thinks the forged size was configured as a {res['module']} module."
    return [Finding(CHECK, FAIL,
                    f"COUNTERFEIT: only {res.get('usable', '?')} usable of {res.get('announced', '?')} announced{pct}",
                    detail, evidence=res)]


def skipped(reason: str) -> list[Finding]:
    return [Finding(CHECK, SKIP, reason)]

