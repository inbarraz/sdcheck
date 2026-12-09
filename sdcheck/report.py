"""Findings, verdict and rendering."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field

PASS, INFO, WARN, FAIL, SKIP = "PASS", "INFO", "WARN", "FAIL", "SKIP"

_COLORS = {PASS: "32", INFO: "36", WARN: "33", FAIL: "31", SKIP: "90"}


@dataclass
class Finding:
    check: str          # section, e.g. "Bus", "CID"
    severity: str       # PASS / INFO / WARN / FAIL / SKIP
    title: str          # one-line statement
    detail: str = ""    # why it matters / how it was derived
    evidence: dict = field(default_factory=dict)


@dataclass
class Report:
    device: str
    facts: dict = field(default_factory=dict)       # raw data collected, for --json
    findings: list[Finding] = field(default_factory=list)
    hints: list[str] = field(default_factory=list)  # follow-up commands / advice

    def add(self, findings):
        self.findings.extend(findings)

    def verdict(self) -> tuple[str, str]:
        sev = {f.severity for f in self.findings}
        capacity_fail = any(f.severity == FAIL and f.check == "Real capacity" for f in self.findings)
        if capacity_fail:
            return "COUNTERFEIT", "The card cannot store what it claims (proven by write/read-back)."
        ran_capacity = any(f.check == "Real capacity" and f.severity == PASS for f in self.findings)
        if FAIL in sev:
            if ran_capacity:
                return ("LIKELY COUNTERFEIT", "The capacity is real, but the card is not what it claims to be "
                        "(e.g. a relabelled no-name card).")
            return "LIKELY COUNTERFEIT", "Strong indicators of a fake; run with --destructive to prove capacity."
        if WARN in sev:
            return "SUSPICIOUS", "Some answers from the card are inconsistent; see warnings."
        if ran_capacity:
            return "GENUINE-LOOKING", "No red flags, and the full advertised capacity is really there."
        return ("GENUINE-LOOKING",
                "No red flags in what the card reports - but cards can lie; only --destructive proves capacity.")


def _c(sev: str, text: str, color: bool) -> str:
    return f"\033[{_COLORS[sev]}m{text}\033[0m" if color else text


def render_text(report: Report, out=sys.stdout, color: bool | None = None) -> None:
    if color is None:
        color = out.isatty() and os.environ.get("NO_COLOR") is None
    w = out.write
    w(f"\nsdcheck report for {report.device}\n{'=' * (19 + len(report.device))}\n")
    section = None
    for f in report.findings:
        if f.check != section:
            section = f.check
            w(f"\n[{section}]\n")
        w(f"  {_c(f.severity, f'{f.severity:<4}', color)}  {f.title}\n")
        if f.detail:
            for line in f.detail.splitlines():
                w(f"        {line}\n")
    verdict, why = report.verdict()
    vsev = {"COUNTERFEIT": FAIL, "LIKELY COUNTERFEIT": FAIL, "SUSPICIOUS": WARN}.get(verdict, PASS)
    w(f"\nVerdict: {_c(vsev, verdict, color)}\n  {why}\n")
    if report.hints:
        w("\nNext steps:\n")
        for h in report.hints:
            w(f"  - {h}\n")
    w("\nManual checks (cannot be automated - see the article's 'Hallmarks' section):\n"
      "  - Model number on the package matches the claimed capacity/speed line (e.g. SanDisk 1 TB Ultra = SDSQUA4-1T00-...)\n"
      "  - UPC/barcode belongs to this exact product, not a smaller card of the same line\n"
      "  - Card print: colours, fonts, logo spacing vs. the vendor's official photo\n"
      "  - Back-side laser markings look like the vendor's (fakes often show a generic part no., e.g. '...32G...')\n\n")


def render_json(report: Report, out=sys.stdout) -> None:
    verdict, why = report.verdict()
    json.dump({
        "device": report.device,
        "verdict": verdict,
        "verdict_reason": why,
        "findings": [asdict(f) for f in report.findings],
        "facts": report.facts,
        "hints": report.hints,
    }, out, indent=2, default=str)
    out.write("\n")
