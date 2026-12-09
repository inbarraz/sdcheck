# sdcheck

One command that checks an SD card for signs of counterfeiting, then prints an analysis and a verdict.
It automates the investigation in
[Anatomy of a Counterfeit: Adventures in Fake microSD Cards](https://crowsolutions.io/articles/post.html?p=2026-12-02-anatomy-of-a-counterfeit)
(Crow Solutions, 2026-12-02).

## Requirements

- **Linux** with a native SD slot (`/dev/mmcblkN`), or **macOS** with the built-in SD reader
  (Apple Silicon/PCIe `AppleSDXC`, which publishes the card's CID and bus mode in the IORegistry).
  With a USB card reader only the capacity and speed tests can run, because USB readers hide
  the card's registers.
- Python 3.10 or newer. Only the standard library is used.
- Real-capacity test: on Linux `f3probe` is used if installed (`sudo apt install f3`). Otherwise,
  and always on macOS (where f3probe does not exist), sdcheck uses its built-in probe.
- Root, for the bus state (debugfs), raw-device speed tests and f3probe.

On macOS the raw CSD/SCR/SSR registers are not available, so the SDXC/SCR consistency checks and the
U/V speed grades are skipped; the card's Class rating is still read.

## Usage

```
sudo ./sdcheck.py                         # auto-detect the card; read-only checks
sudo ./sdcheck.py /dev/mmcblk0 --claimed-capacity 1T --claimed-speed 120
sudo ./sdcheck.py /dev/mmcblk0 --destructive   # + f3probe and write test: ERASES THE CARD
sudo ./sdcheck.py --json                  # machine-readable output
sudo ./sdcheck.py /dev/disk4 --destructive --probe builtin   # macOS: device is /dev/diskN
```

`--destructive` asks you to type the device name unless you pass `--yes`. It refuses to touch a disk
that holds a system mount, and it unmounts the card's partitions first. Afterwards the card must be
reformatted.

Exit code: 0 genuine-looking, 1 suspicious, 3 (likely) counterfeit, 2 usage or device error.

## What it checks

| Section | Source | Red flags |
|---|---|---|
| Bus | `/sys/kernel/debug/mmcX/ios`, `dmesg` | Only "sd high-speed" at 50 MHz / 3.3 V (≤ 25 MB/s) on a card that claims UHS-I (on the package or in its own SSR) |
| CID | `/sys/block/mmcblkN/device/{name,manfid,oemid,serial,date,...}`, raw `cid` | A known fake manfid/oemid pair (e.g. 0x05/0x000c), an OEM ID that doesn't belong to the claimed maker, a fake name (`asdfg`), a tiny serial, a future or unset date, a capacity in the name that doesn't match, a bad CRC7 |
| Reported capacity | sysfs size, lsblk, CSD, SCR, SSR | Reports more than a decimal *N* GB (e.g. exactly 1000 GiB for "1 TB"), a round binary size, SDXC capacity with SDHC-era SCR security, a mismatch with the `--claimed-capacity` from the package |
| Real capacity | `f3probe --destructive`, or the built-in probe | Counterfeit type limbo / wraparound / chain, usable size far below the announced size |
| Speed | O_DIRECT sequential read / write | Read under half of `--claimed-speed`, write below the card's own Class/U/V rating |

The manufacturer ID table comes from Matt Cole's survey, <https://www.bahjeez.com/sd-card-manufacturer-ids/>.

Notes:
- The register checks only ask the card about itself, and a card can lie. Only the destructive
  f3probe test proves the capacity.
- The host powers idle cards down, so sdcheck reads from the card before it reads `ios`.
- Some hosts (e.g. Realtek rtsx) strip the CID CRC. In that case the checksum is reported as
  unavailable, not as bad.

## The built-in probe

The probe writes about 1,000 uniquely tagged 4 KiB blocks across the whole announced range, in random
order, including every power-of-two edge. It then writes 256 MiB at the start of the card, which flushes
the card's cache and also measures write speed, and reads every block back:

- all blocks intact: the capacity is real;
- blocks lost past some point: a *limbo* fake (writes beyond the real flash are dropped);
- a block returns another block's tag: a *wraparound* fake (high address bits are ignored).

It then narrows the boundary down to 64 MiB. Like f3probe, it samples the card rather than filling it,
and takes well under a minute on a genuine card.

## Tests

```
python3 -m unittest
```

The test fixtures are the fake and genuine card outputs quoted in the article, plus a real SanDisk 16 GB card.
