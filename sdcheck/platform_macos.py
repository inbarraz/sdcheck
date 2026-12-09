"""macOS data collection: diskutil + IORegistry (AppleSDXC built-in reader).

Macs with a PCIe built-in SD reader (AppleSDXCSlot) publish the card's CID
fields and the negotiated bus mode in the IORegistry - no root needed.
USB readers expose only size and vendor strings.
"""

from __future__ import annotations

import plistlib
import re
import subprocess

from sdcheck.checks.bus import TIMING


class DeviceError(Exception):
    pass


def _plist(cmd: list[str]):
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=30, check=True).stdout
    except (OSError, subprocess.SubprocessError) as e:
        raise DeviceError(f"{' '.join(cmd)} failed: {e}") from e
    return plistlib.loads(out) if out.strip() else None


def disk_info(kname: str) -> dict:
    info = _plist(["diskutil", "info", "-plist", kname])
    if not info:
        raise DeviceError(f"{kname}: no such disk")
    return info


def resolve_device(arg: str) -> str:
    name = arg.removeprefix("/dev/")
    name = re.sub(r"^r(disk)", r"\1", name)
    if not re.fullmatch(r"disk\d+(s\d+)?", name):
        raise DeviceError(f"{arg}: expected a disk like /dev/disk4")
    info = disk_info(name)
    return info.get("ParentWholeDisk", name)


def is_card_like(info: dict) -> bool:
    if info.get("OSInternalMedia") or info.get("VirtualOrPhysical") == "Virtual":
        return False
    return bool(info.get("RemovableMedia") or info.get("Ejectable") or info.get("BusProtocol") == "Secure Digital")


def candidate_devices() -> list[str]:
    listing = _plist(["diskutil", "list", "-plist", "physical"]) or {}
    out = []
    for disk in listing.get("WholeDisks", []):
        try:
            info = disk_info(disk)
        except DeviceError:
            continue
        if is_card_like(info) and info.get("Size", info.get("TotalSize", 0)) > 0:
            out.append(disk)
    return out


def raw_path(kname: str) -> str:
    return f"/dev/r{kname}"


SPEED_MODES = {
    "UHS: SDR104": 6, "UHS: SDR50": 5, "UHS: DDR50": 7, "UHS: SDR25": 4, "UHS: SDR12": 3,
    "High Speed": 2, "Default Speed": 0,
}


def sd_slot() -> dict | None:
    try:
        slots = _plist(["ioreg", "-r", "-c", "AppleSDXCSlot", "-a"])
    except DeviceError:
        return None
    return slots[0] if slots else None


def slot_to_facts(slot: dict) -> dict:
    """Convert AppleSDXCSlot properties into the Linux-shaped facts the checks use."""
    cc = slot.get("Card Characteristics") or {}
    facts: dict = {}
    if cc:
        rev = str(cc.get("Product Revision Level", "0.0")).split(".")
        date = re.fullmatch(r"(\d{4})-(\d{1,2})", str(cc.get("Manufacturing Date", "")))
        facts["sysfs"] = {
            "name": cc.get("Product Name"),
            "manfid": f"0x{int(cc.get('Manufacturer ID', 0)):06x}",
            "oemid": f"0x{int(cc.get('Application ID', 0)) & 0xFFFF:04x}",
            "serial": f"0x{int(cc.get('Serial Number', 0)) & 0xFFFFFFFF:08x}",
            "date": f"{int(date.group(2)):02d}/{date.group(1)}" if date else None,
            "hwrev": f"0x{int(rev[0]):x}",
            "fwrev": f"0x{int(rev[1]) if len(rev) > 1 else 0:x}",
            "type": "SD",
        }
        facts["card_type"] = cc.get("Card Type")
        facts["sd_spec"] = cc.get("Specification Version")
        facts["block_count"] = cc.get("Block Count")
        # 'Speed Class' is the raw SSR SPEED_CLASS code (4 = Class 10)
        if "Speed Class" in cc:
            facts["ssr"] = {"speed_class": {0: 0, 1: 2, 2: 4, 3: 6, 4: 10}.get(cc["Speed Class"])}
    mode = slot.get("Speed Mode")
    if mode:
        code = SPEED_MODES.get(mode, 5 if "UHS" in mode else 0)
        uhs = code in (3, 4, 5, 6, 7)
        width = int(slot.get("Bus Width", 4))
        facts["ios"] = {
            "timing spec": (code, TIMING.get(code, mode)),
            "clock": (int(slot.get("Calculated Clock Frequency (MHz)", 0)) * 1_000_000, ""),
            "bus width": ({1: 0, 4: 2, 8: 3}.get(width, 2), f"{width} bits"),
            "power mode": (2, "on"),
            "signal voltage": (1, "1.80 V (implied by UHS)") if uhs else (0, "3.30 V"),
        }
    facts["host_uhs2"] = slot.get("Host Supports UHS-II")
    return facts


def collect(kname: str, wake=None) -> dict:
    info = disk_info(kname)
    size = info.get("Size") or info.get("TotalSize")
    facts: dict = {"kname": kname, "dev": f"/dev/{kname}", "platform": "macos",
                   "size_bytes": size, "logical_block": info.get("DeviceBlockSize", 512),
                   "lsblk": partitions(kname), "diskutil": {k: info.get(k) for k in (
                       "MediaName", "BusProtocol", "Internal", "RemovableMedia", "DeviceTreePath")}}
    slot = sd_slot() if info.get("BusProtocol") == "Secure Digital" else None
    sfacts = slot_to_facts(slot) if slot else {}
    blocks = sfacts.get("block_count")
    if sfacts.get("sysfs") and (not blocks or blocks * 512 == size):
        facts["kind"] = "mmc"
        facts.update(sfacts)
        facts["raw"] = {}
        facts["host"] = "AppleSDXC"
        facts["dmesg"] = f"AppleSDXC: {sfacts.get('card_type', 'SD')} card, spec {sfacts.get('sd_spec')}, " \
                         f"mode {slot.get('Speed Mode')}" if slot else None
    else:
        facts["kind"] = "usb"
        facts["usb_model"] = info.get("MediaName")
    return facts


def partitions(kname: str) -> list[dict]:
    listing = _plist(["diskutil", "list", "-plist", kname]) or {}
    out = []
    for d in listing.get("AllDisksAndPartitions", []):
        if d.get("DeviceIdentifier") != kname:
            continue
        out.append({"name": kname, "size": d.get("Size"), "label": None, "mountpoints": []})
        for p in d.get("Partitions", []) + d.get("APFSVolumes", []):
            mp = p.get("MountPoint")
            out.append({"name": p.get("DeviceIdentifier"), "size": p.get("Size"),
                        "label": p.get("VolumeName"), "mountpoints": [mp] if mp else []})
    return out


SYSTEM_MOUNTS = {"/", "/System/Volumes/Data", "/System/Volumes/Preboot", "/System/Volumes/VM"}


def unmount_all(facts: dict) -> None:
    info = disk_info(facts["kname"])
    if not is_card_like(info) or info.get("OSInternalMedia"):
        raise DeviceError(f"{facts['dev']} does not look like a removable card: refusing")
    for part in facts["lsblk"]:
        for mp in part["mountpoints"]:
            if mp in SYSTEM_MOUNTS:
                raise DeviceError(f"{part['name']} is mounted at {mp}: refusing to touch a system disk")
    subprocess.run(["diskutil", "unmountDisk", facts["dev"]], check=True, capture_output=True)
