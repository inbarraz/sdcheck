# sdcheck

One command that checks an SD / microSD card for signs of counterfeiting, then prints an analysis and
a verdict.

It automates the investigation in
[Anatomy of a Counterfeit: Adventures in Fake microSD Cards](https://crowsolutions.io/articles/post.html?p=2026-12-02-anatomy-of-a-counterfeit)
(Crow Solutions, 2026-12-02). That article examines a "SanDisk 1 TB, 120 MB/s" card that turned out
to be a ~32 GB no-name card, and it looks at the card in layers:

| Article section | What it looks at | sdcheck section |
|---|---|---|
| The Hallmarks | packaging, model number, UPC, card print | printed as a manual checklist |
| Poking the Card Lightly | `dmesg`, `/sys/kernel/debug/mmc0/ios`: the bus mode the card negotiates | **Bus** |
| The registers | CID fields: name, manfid, oemid, serial, date | **CID** |
| The registers (capacity) | `/sys/block/.../size`, `lsblk`: what the card announces | **Reported capacity** |
| The Assay | `f3probe --destructive`: what the card can really store | **Real capacity** |
| The Intrinsic Value | "it is also a slower card" | **Speed** |

sdcheck adds a few checks the article doesn't make: the CID checksum, the CSD/SCR/SSR registers, the
card's own speed-class claims compared with measured speed, and a built-in capacity probe for systems
without f3probe. Every check is described in [docs/CHECKS.md](docs/CHECKS.md).

## Contents

- [Quick start](#quick-start)
- [Requirements](#requirements)
- [Usage](#usage)
- [Reading the report](#reading-the-report)
- [Platform support](#platform-support)
- [Safety](#safety)
- [The built-in capacity probe](#the-built-in-capacity-probe)
- [Limitations](#limitations)
- [Development](#development)
- [Credits](#credits)

## Quick start

```sh
git clone https://github.com/inbarraz/sdcheck && cd sdcheck
sudo ./sdcheck.py                          # read-only checks on the inserted card
sudo ./sdcheck.py /dev/mmcblk0 --destructive   # + prove the real capacity (ERASES THE CARD)
```

Nothing to install: it's a single Python package that uses only the standard library.

## Requirements

- **Python 3.10 or newer** (standard library only).
- **Linux** or **macOS**. See [Platform support](#platform-support) for which reader shows what.
- **Root** (`sudo`) for the full set of tests. Without root, sdcheck still runs whatever it can
  and marks the rest as SKIP with the reason.
  - Linux: the bus state (debugfs), raw-device speed tests and the capacity probe need root.
  - macOS: the bus state and card identity are readable without root, but the speed tests and the
    capacity probe need root.
- **f3** (optional, Linux only): `sudo apt install f3`. If `f3probe` is installed, `--destructive`
  uses it; otherwise sdcheck uses its built-in probe. Homebrew's f3 for macOS only ships
  `f3write`/`f3read`, not f3probe, so macOS always uses the built-in probe.

## Usage

```
sudo ./sdcheck.py [device] [options]
python3 -m sdcheck [device] [options]      # equivalent, from the repository root
```

`device` is the whole card or one of its partitions: `/dev/mmcblk0`, `/dev/mmcblk0p1`, `/dev/sdb`
(Linux), `/dev/disk4`, `/dev/rdisk4`, `/dev/disk4s1` (macOS). Partitions are resolved to their disk.
If you leave it out, sdcheck looks for SD cards and removable disks. It uses the card if there is
exactly one and refuses to guess otherwise. `--destructive` always requires an explicit device.

| Option | Meaning |
|---|---|
| `--destructive` | Also prove the real capacity (f3probe or the built-in probe) and measure write speed. **Erases all data on the card.** |
| `--yes` | Don't ask for confirmation before `--destructive`. |
| `--probe {auto,f3,builtin}` | Capacity probe for `--destructive`. `auto` (default) uses f3probe if installed, otherwise the built-in probe. |
| `--claimed-capacity SIZE` | Capacity printed on the package, e.g. `1T`, `128G`, `512GB`. Enables the "announced vs. package" check. |
| `--claimed-speed MB/S` | Read speed printed on the package, e.g. `120`. Enables the "UHS claim vs. negotiated bus" and "measured vs. claimed read speed" checks. |
| `--read-mb MIB` | Size of the sequential read test (default 256; `0` skips it). |
| `--write-mb MIB` | Size of the sequential write test (default 256; `0` skips it with f3probe). With the built-in probe this is also the cache-flush size, which is at least 64. |
| `--json` | Machine-readable output instead of the text report. |
| `--no-color` | Plain text. Color is also off when the output isn't a terminal or `NO_COLOR` is set. |
| `--version` | Print the version. |

Examples:

```sh
sudo ./sdcheck.py                                               # auto-detect, read-only
sudo ./sdcheck.py /dev/mmcblk0 --claimed-capacity 1T --claimed-speed 120
sudo ./sdcheck.py /dev/mmcblk0 --destructive                    # Linux, f3probe if installed
sudo ./sdcheck.py /dev/mmcblk0 --destructive --probe builtin    # Linux, force the built-in probe
sudo ./sdcheck.py /dev/disk4 --destructive                      # macOS (see `diskutil list`)
sudo ./sdcheck.py --json > report.json
```

Progress messages go to stderr. The report goes to stdout.

### Exit status

| Code | Meaning |
|---|---|
| 0 | GENUINE-LOOKING |
| 1 | SUSPICIOUS |
| 2 | Usage error, device not found, refused or aborted |
| 3 | LIKELY COUNTERFEIT or COUNTERFEIT |

## Reading the report

Each finding has a severity:

| | Meaning |
|---|---|
| `PASS` | Checked, and consistent with a genuine card |
| `INFO` | A fact, shown for context (e.g. the raw register values, the measured speed) |
| `WARN` | Inconsistent or unusual. Common on fakes, but it can have an innocent explanation |
| `FAIL` | A strong counterfeit indicator |
| `SKIP` | Couldn't run here; the reason is given (no root, USB reader, not `--destructive`, ...) |

The verdict at the end:

| Verdict | When |
|---|---|
| **COUNTERFEIT** | The capacity probe proved the card loses data below its announced capacity |
| **LIKELY COUNTERFEIT** | At least one FAIL from another check (e.g. a known fake ID, a fake product name). If the capacity probe passed, the card's capacity is real but its identity is fake (e.g. a relabelled no-name card). |
| **SUSPICIOUS** | No FAIL, but at least one WARN |
| **GENUINE-LOOKING** | No FAIL or WARN. Without `--destructive`, this only means the card tells a consistent story, because a card can lie about itself. With it, the capacity is also proven. |

After a destructive run, "Next steps" shows how to reformat the card, or how to restrict a counterfeit
to the part of it that really works. The report always ends with the manual checks from the article
(packaging, model number, UPC, card print), which software can't do.

The JSON output (`--json`) has `device`, `verdict`, `verdict_reason`, `findings` (each with `check`,
`severity`, `title`, `detail`, `evidence`), `facts` (all the raw data collected, including the
f3probe output) and `hints`.

Sample report for a genuine card (Linux, read-only):

```
[Bus]
  INFO  Kernel: mmc0: new UHS-I speed SDR104 SDHC card at address aaaa
  PASS  Negotiated UHS-I: sd uhs SDR104 at 208 MHz, 4-bit, 1.80 V; bus ceiling ~104 MB/s

[CID]
  INFO  name='SC16G' manfid=0x03 oemid=0x5344 (SD) serial=0xdc6412b8 date=08/2018 hwrev=0x8 fwrev=0x0
  PASS  Manufacturer: SanDisk (brands: SanDisk, WD)
  PASS  Product name 'SC16G' matches the reported capacity
  INFO  CID checksum not available (this host strips the CRC)

[Reported capacity]
  INFO  Card announces 15,931,539,456 bytes = 15.93 GB = 14.84 GiB
  PASS  Looks like a normal 16 GB card (99.6% of decimal 16 GB)
  ...
Verdict: GENUINE-LOOKING
```

For the article's counterfeit, sdcheck reports (reconstructed from the article's data, see the tests):
FAIL for the manufacturer/OEM pair 0x05/0x000c (a known fake signature), FAIL for the product name
`asdfg`, WARN for the serial 0x00000012, WARN for announcing exactly 1000 GiB (more than any real
"1 TB" card), WARN for negotiating only "sd high-speed" (≤ 25 MB/s) on a "120 MB/s" card, and FAIL
from f3probe: limbo, 31.98 GB usable of 1000 GB. The verdict is **COUNTERFEIT**.

## Platform support

| | Linux, native slot (`/dev/mmcblkN`) | macOS, built-in reader (`AppleSDXC`) | Any OS, USB card reader |
|---|---|---|---|
| Bus mode and clock | ✔ debugfs `ios` (root), `dmesg` | ✔ IORegistry | ✘ hidden by the reader |
| CID: manufacturer, OEM, name, serial, date, revision | ✔ sysfs | ✔ IORegistry | ✘ |
| CID checksum | ✔ if the host keeps it | ✘ | ✘ |
| CSD / SCR / SSR (SD class, security version, U/V/A grades, protected area) | ✔ sysfs | Class rating only | ✘ |
| Reported capacity | ✔ | ✔ diskutil | ✔ |
| Real capacity | ✔ f3probe or built-in | ✔ built-in | ✔ |
| Read / write speed | ✔ `O_DIRECT` | ✔ `/dev/rdiskN` + `F_NOCACHE` | ✔ (limited by the reader) |

Tested on:
- **Linux:** Ubuntu 24.04 (kernel 7.0), Dell laptop with a built-in Realtek (`rtsx_pci_sdmmc`) reader.
- **macOS:** macOS 26.7, MacBook Pro (M2 Max) with a built-in reader (Genesys GL9755, `AppleSDXC`).

Notes:
- Laptops' "built-in" readers are often USB devices internally (`/dev/sdX` on Linux). They behave like
  a USB reader, and the card registers are not visible.
- On Linux the host powers an idle card down, and `ios` then reads "power mode: off, 0 Hz". sdcheck
  reads from the card just before reading `ios`, to wake it.
- On macOS the speed tests use 1 MiB requests, because the AppleSDXC driver is about twice as fast with
  them as with 4 MiB requests (91.8 vs. 41.6 MB/s measured with `dd`).
- macOS doesn't report the signal voltage. sdcheck shows "1.80 V (implied by UHS)" for UHS modes.

## Safety

- Without `--destructive`, sdcheck **never writes** to the card. It only reads the registers and the
  first `--read-mb` MiB of the card.
- With `--destructive`:
  - it requires an explicit device, and asks you to type the device name to confirm (unless `--yes`);
  - it refuses a disk that holds a system mount (`/`, `/boot`, `/home`, swap, ...), and on macOS
    anything that isn't removable/ejectable media, or is the OS's internal media;
  - it unmounts the card's partitions first;
  - **the partition table and filesystem are destroyed.** Reformat afterwards. sdcheck prints the
    command to use, e.g. `sudo diskutil eraseDisk FAT32 CARD MBRFormat /dev/disk4` on macOS (FAT32
    for cards up to 32 GB, ExFAT above), or the SD Association's SD Card Formatter.
- For a counterfeit, "Next steps" shows how to use only the part of the card that works: the
  `f3fix` command from f3probe on Linux, or a `diskutil partitionDisk` command on macOS. Even then,
  don't trust such a card with data you care about.

## The built-in capacity probe

`sdcheck/checks/probe.py` is used on macOS, and on Linux when f3probe isn't installed or
`--probe builtin` is given. It works like f3probe:

1. Write about 1,000 uniquely tagged 4 KiB blocks, spread evenly across the whole announced range, in
   random order. Extra blocks go at every power-of-two boundary (2^k − 4 KiB and 2^k) and at the last
   block. Each block carries a magic value, a random per-run nonce, its own address and pseudo-random
   fill derived from those.
2. Write `--write-mb` (default 256 MiB) of random data at the start of the card. This pushes the earlier
   writes out of any cache in the card, and its timing is the write-speed result. The probe samples
   start after this region.
3. Read every block back:
   - all blocks intact: the announced capacity is real;
   - blocks lost (zeros, garbage, stale data) from some address onward: a **limbo** fake, where writes
     beyond the real flash are silently dropped;
   - a block that comes back with *another* block's tag: a **wraparound** fake, where the card ignores
     high address bits, so high addresses alias onto low ones.
4. If something failed, write 64 more samples between the last good and the first bad block, and repeat
   (up to 4 rounds) until the boundary is known to within 64 MiB. That gives the usable size.

On a genuine 16 GB card it takes about 25 seconds. It was validated against f3probe on the same card,
and against simulated limbo and wraparound cards in the unit tests.

## Limitations

- **Cards can lie.** Everything except the capacity probe and the speed tests is the card describing
  itself. A carefully forged card can copy a genuine card's CID, CSD and SSR. In that case only
  `--destructive` reveals it.
- **Non-power-of-two wraparound isn't detected by the built-in probe.** A wraparound fake ignores
  high address bits, so it normally wraps at a power of two R (e.g. 16 GiB or 32 GiB). The probe then
  catches it, because the sample at 2R − 4 KiB lands on the sample at R − 4 KiB and reads back with the
  wrong tag. If a fake's firmware instead wrapped at an arbitrary size (e.g. "address modulo 31.98 GB"),
  each sample would usually land on a free spot, read back correctly, and the card would PASS. The card
  would still overwrite earlier data once filled. Such firmware hasn't been seen in practice, and
  f3probe handles this case better. On Linux, prefer f3probe (`sudo apt install f3`). To be completely
  sure about any card, fill it entirely with `f3write`/`f3read` (from f3, available on macOS through
  Homebrew), which takes as long as writing the whole card.
- **Sampling, not full coverage.** Both f3probe and the built-in probe test samples spread across the
  card. They prove the card holds data across its whole range, not that every block is healthy. For
  that, use `f3write`/`f3read` or `badblocks -w`.
- **Large caches.** The built-in probe flushes 256 MiB. A fake with a larger write cache could keep the
  beyond-capacity samples in its cache and pass. Raise `--write-mb` if you suspect this. f3probe
  measures the cache size itself.
- **Reader limits.** "Only high-speed" bus mode is meaningful only if the reader supports UHS-I. Most
  USB readers and some laptop readers don't. The measured speed is limited by the reader too: UHS-I
  SDR104 tops out at ~104 MB/s, so cards sold as "170/200 MB/s" (which needs SanDisk's proprietary
  DDR200 reader) will measure lower. This is normal and isn't flagged.
- **Speed-class rule of thumb.** The write test is a 256 MiB sequential write. Speed classes are
  defined for writes aligned to the card's allocation unit, so a genuine card that is close to its
  rating can occasionally measure slightly under it.
- **macOS** doesn't expose the raw CSD, SCR or SSR registers. The SDXC/SCR consistency check, the
  U/V/A grades and the CID checksum are skipped there.
- **The manufacturer ID table** (`sdcheck/manfid.py`) is a snapshot of a community survey. An
  "unknown manufacturer" WARN on a legitimate small brand is possible.
- **f3probe output parsing** was written against, and tested with, f3 8.0 (Ubuntu 24.04). If a
  future f3 changes its wording, the finding shows "Could not interpret f3probe output" (WARN) with
  the raw output.
- **SDUC cards** (> 2 TB) are decoded but untested.
- **Not tested against a physical counterfeit yet.** Detection of fakes is tested with the article's
  published outputs and with simulated fake cards, not with a real fake card.

## Development

```sh
python3 -m unittest -v        # 29 tests, no hardware needed
```

Architecture, data flow, the `facts` structure, how to add a check and how the tests are built are in
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md). Every finding and threshold is in
[docs/CHECKS.md](docs/CHECKS.md).

## Credits

- The tests and their interpretation follow Crow Solutions,
  [Anatomy of a Counterfeit](https://crowsolutions.io/articles/post.html?p=2026-12-02-anatomy-of-a-counterfeit).
- The manufacturer/OEM ID table comes from Matt Cole's microSD card survey:
  <https://www.bahjeez.com/sd-card-manufacturer-ids/>.
- f3, Fight Flash Fraud, by Michel Machado: <https://github.com/AltraMayor/f3>.
- Register layouts follow the SD Association's *Physical Layer Simplified Specification*.
