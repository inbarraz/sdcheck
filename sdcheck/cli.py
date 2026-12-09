"""sdcheck command line."""

from __future__ import annotations

import argparse
import os
import re
import sys

from sdcheck import __version__
from sdcheck.checks import bus, capacity, cid, f3, speed
from sdcheck.registers import decode_ssr
from sdcheck.report import SKIP, Finding, Report, render_json, render_text

_UNITS = {"": 1, "B": 1, "K": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}


def parse_size(text: str) -> int:
    m = re.fullmatch(r"\s*([\d.]+)\s*([KMGT]?)B?\s*", text.upper())
    if not m:
        raise argparse.ArgumentTypeError(f"bad size {text!r} (examples: 64G, 1T, 512GB)")
    return int(float(m.group(1)) * _UNITS[m.group(2)])


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="sdcheck",
        description="Check an SD card for signs of counterfeiting (bus mode, CID/CSD registers, "
                    "announced vs. real capacity, speed).",
        epilog="Run with sudo for the full set of tests. --destructive ERASES THE CARD.")
    p.add_argument("device", nargs="?", help="card device, e.g. /dev/mmcblk0 (default: auto-detect)")
    p.add_argument("--destructive", action="store_true",
                   help="also run f3probe (real capacity) and a write-speed test; ERASES ALL DATA on the card")
    p.add_argument("--yes", action="store_true", help="do not ask for confirmation before --destructive")
    p.add_argument("--claimed-capacity", type=parse_size, metavar="SIZE",
                   help="capacity printed on the package, e.g. 1T or 128G")
    p.add_argument("--claimed-speed", type=float, metavar="MB/S",
                   help="read speed printed on the package, e.g. 120")
    p.add_argument("--read-mb", type=int, default=256, metavar="MIB", help="read-test size (default 256, 0 = skip)")
    p.add_argument("--write-mb", type=int, default=256, metavar="MIB", help="write-test size (default 256, 0 = skip)")
    p.add_argument("--json", action="store_true", help="machine-readable output")
    p.add_argument("--no-color", action="store_true")
    p.add_argument("--version", action="version", version=f"sdcheck {__version__}")
    return p


def err(msg: str) -> int:
    print(f"sdcheck: {msg}", file=sys.stderr)
    return 2


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if not sys.platform.startswith("linux"):
        return err("only Linux is supported so far (macOS support is planned)")
    from sdcheck import platform_linux as L

    is_root = os.geteuid() == 0
    try:
        if args.device:
            kname = L.resolve_device(args.device)
        else:
            cands = L.candidate_devices()
            if len(cands) != 1:
                return err("no SD card found" if not cands else
                           f"several candidate cards ({', '.join(cands)}): name one")
            if args.destructive:
                return err(f"--destructive needs an explicit device (found /dev/{cands[0]})")
            kname = cands[0]
    except L.DeviceError as e:
        return err(str(e))
    dev = f"/dev/{kname}"

    facts = L.collect(kname, wake=(lambda: speed.wake(dev)) if is_root else None)
    report = Report(dev, facts=facts)
    if not is_root:
        report.add([Finding("General", SKIP, "Not running as root: bus state, speed and capacity tests are limited",
                            f"Re-run as: sudo {' '.join(sys.argv)}")])

    ssr = decode_ssr(facts["raw"]["ssr"]) if facts.get("raw", {}).get("ssr") else None
    report.add(bus.analyze(facts, ssr, args.claimed_speed, is_root))
    report.add(cid.analyze(facts))
    report.add(capacity.analyze(facts, args.claimed_capacity))

    read_mbps = write_mbps = None
    if args.destructive:
        if not is_root:
            return err("--destructive needs root")
        if not confirm(dev, facts, args.yes):
            return err("aborted")
        try:
            L.unmount_all(facts)
        except (L.DeviceError, OSError) as e:
            return err(f"cannot unmount: {e}")
        if f3.available():
            progress("running f3probe --destructive (seconds to ~15 minutes)...", args)
            rc, out = f3.run(dev, destructive=True)
            res = f3.parse(out)
            facts["f3probe"] = out
            report.add(f3.analyze(res, out))
            if res.get("result") == "counterfeit" and res.get("fix"):
                report.hints.append(f"Make the card usable at its real size: sudo {res['fix']} && sudo mkfs.vfat {dev}p1 "
                                    "(still: don't trust it with data you care about)")
        else:
            report.add(f3.skipped("f3probe not installed (sudo apt install f3)"))
        if args.write_mb:
            progress(f"write test ({args.write_mb} MiB)...", args)
            write_mbps = speed.write_test(dev, args.write_mb << 20)
        report.hints.append(f"The card's partition table/filesystem was overwritten - reformat before use "
                            f"(e.g. the SD Association's SD Card Formatter, or mkfs.exfat after partitioning {dev}).")
    else:
        report.add(f3.skipped("Not run: proving the real capacity requires writing to the card (--destructive)"))

    if is_root and args.read_mb:
        progress(f"read test ({args.read_mb} MiB)...", args)
        try:
            read_mbps = speed.read_test(dev, args.read_mb << 20)
        except OSError as e:
            report.add([Finding("Speed", SKIP, f"Read test failed: {e}")])
    ceiling = bus.bus_ceiling_mbps(facts["ios"]) if facts.get("ios") else None
    report.add(speed.analyze(read_mbps, write_mbps, ceiling, ssr, args.claimed_speed,
                             (args.read_mb << 20, args.write_mb << 20)))

    if args.json:
        render_json(report)
    else:
        render_text(report, color=False if args.no_color else None)
    verdict = report.verdict()[0]
    return {"GENUINE-LOOKING": 0, "SUSPICIOUS": 1}.get(verdict, 3)


def progress(msg: str, args) -> None:
    print(f"sdcheck: {msg}", file=sys.stderr, flush=True)


def confirm(dev: str, facts: dict, yes: bool) -> bool:
    parts = ", ".join(f"/dev/{p['name']} {p.get('label') or ''} {' '.join(p['mountpoints'])}".strip()
                      for p in facts["lsblk"][1:]) or "no partitions"
    print(f"\n*** --destructive will ERASE ALL DATA on {dev} "
          f"({(facts.get('size_bytes') or 0) / 1e9:.1f} GB; {parts}) ***", file=sys.stderr)
    if yes:
        return True
    try:
        answer = input(f"Type the device name ({os.path.basename(dev)}) to continue: ")
    except EOFError:
        return False
    return answer.strip() in (dev, os.path.basename(dev))
