"""Linux data collection: sysfs, debugfs, dmesg, lsblk."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path

SYS_BLOCK = Path("/sys/block")
DEBUGFS = Path("/sys/kernel/debug")


class DeviceError(Exception):
    pass


def _read(path: Path) -> str | None:
    try:
        return path.read_text().strip()
    except OSError:
        return None


def resolve_device(arg: str) -> str:
    """Map /dev/mmcblk0p1, mmcblk0, /dev/sdb1 ... to the whole-disk kernel name."""
    name = os.path.basename(os.path.realpath(arg if arg.startswith("/") else f"/dev/{arg}"))
    if (SYS_BLOCK / name).exists():
        return name
    for disk in SYS_BLOCK.iterdir():
        if (disk / name).exists():  # partition directory lives under its disk
            return disk.name
    raise DeviceError(f"{arg}: no such block device")


def candidate_devices() -> list[str]:
    out = []
    for disk in sorted(SYS_BLOCK.iterdir()):
        n = disk.name
        if re.fullmatch(r"mmcblk\d+", n) and _read(disk / "device" / "type") == "SD":
            out.append(n)
        elif re.fullmatch(r"sd[a-z]+", n) and _read(disk / "removable") == "1" and _read(disk / "size") not in (None, "0"):
            out.append(n)
    return out


def raw_path(kname: str) -> str:
    return f"/dev/{kname}"


def device_kind(kname: str) -> str:
    if kname.startswith("mmcblk") and (SYS_BLOCK / kname / "device" / "cid").exists():
        return "mmc"
    real = os.path.realpath(SYS_BLOCK / kname)
    return "usb" if "/usb" in real else "other"


def mmc_host(kname: str) -> str | None:
    # /sys/block/mmcblk0/device -> .../mmc_host/mmc0/mmc0:aaaa
    real = Path(os.path.realpath(SYS_BLOCK / kname / "device"))
    return real.parent.name if real.parent.name.startswith("mmc") else None


CID_FIELDS = ("name", "manfid", "oemid", "serial", "date", "fwrev", "hwrev", "type")
RAW_REGS = ("cid", "csd", "scr", "ssr", "ocr")


def collect(kname: str, wake=None) -> dict:
    """Gather everything we can about the card without writing to it.

    `wake` is called before reading debugfs/ios: the host powers the card down
    when idle, and ios then shows 'power mode: off / 0 Hz'.
    """
    blk = SYS_BLOCK / kname
    facts: dict = {"kname": kname, "dev": f"/dev/{kname}", "platform": "linux", "kind": device_kind(kname)}
    sectors = _read(blk / "size")
    facts["size_bytes"] = int(sectors) * 512 if sectors else None  # always 512-byte units
    facts["logical_block"] = int(_read(blk / "queue" / "logical_block_size") or 512)
    facts["lsblk"] = lsblk(kname)

    if facts["kind"] == "mmc":
        dev = blk / "device"
        facts["sysfs"] = {f: _read(dev / f) for f in CID_FIELDS}
        facts["raw"] = {r: _read(dev / r) for r in RAW_REGS}
        host = mmc_host(kname)
        facts["host"] = host
        facts["ios"] = read_ios(host, wake) if host else None
        facts["dmesg"] = dmesg_card_line(host) if host else None
    else:
        facts["usb_model"] = " ".join(filter(None, (_read(blk / "device" / "vendor"), _read(blk / "device" / "model"))))
    return facts


def read_ios(host: str, wake=None) -> dict | None:
    path = DEBUGFS / host / "ios"
    if wake:
        wake()
    text = _read(path)
    if text is None:
        return None
    return parse_ios(text)


def parse_ios(text: str) -> dict:
    """Parse /sys/kernel/debug/mmcX/ios into {key: (number, description)}."""
    out = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        key, val = (s.strip() for s in line.split(":", 1))
        m = re.match(r"(\d+)\s*(?:Hz)?\s*(?:\((.*)\))?", val)
        if m:
            out[key] = (int(m.group(1)), m.group(2) or "")
    return out


def dmesg_card_line(host: str) -> str | None:
    try:
        text = subprocess.run(["dmesg"], capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return None
    lines = [l for l in text.splitlines() if re.search(rf"\b{host}: new .* card at address", l)]
    return lines[-1] if lines else None


def lsblk(kname: str) -> list[dict]:
    try:
        out = subprocess.run(
            ["lsblk", "-J", "-b", "-o", "NAME,SIZE,FSTYPE,LABEL,MOUNTPOINTS", f"/dev/{kname}"],
            capture_output=True, text=True, timeout=10, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    devs = json.loads(out).get("blockdevices", [])
    flat = []
    for d in devs:
        flat.append(d)
        flat.extend(d.get("children", []))
    for d in flat:
        d.pop("children", None)
        d["mountpoints"] = [m for m in (d.get("mountpoints") or []) if m]
    return flat


SYSTEM_MOUNTS = {"/", "/boot", "/boot/efi", "/usr", "/var", "/home", "[SWAP]"}


def unmount_all(facts: dict) -> None:
    for part in facts["lsblk"]:
        for mp in part["mountpoints"]:
            if mp in SYSTEM_MOUNTS:
                raise DeviceError(f"/dev/{part['name']} is mounted at {mp}: refusing to touch a system disk")
    for part in facts["lsblk"]:
        if part["mountpoints"]:
            subprocess.run(["umount", f"/dev/{part['name']}"], check=True)
