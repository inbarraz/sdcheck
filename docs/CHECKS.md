# Check reference

Every finding sdcheck can produce: what it reads, the exact rule, and why the rule points to a
counterfeit. The sections match the report. Where a check follows the article
([Anatomy of a Counterfeit](https://crowsolutions.io/articles/post.html?p=2026-12-02-anatomy-of-a-counterfeit)),
the article's fake and genuine values are quoted.

Severities: `PASS` consistent with genuine · `INFO` context · `WARN` suspicious · `FAIL` strong
indicator · `SKIP` couldn't run. See the [README](../README.md#reading-the-report) for how they combine
into a verdict.

---

## General

| Severity | Finding | Rule |
|---|---|---|
| SKIP | Not running as root: … are skipped | `euid != 0`. Linux: bus state, speed and capacity. macOS: speed and capacity. |

---

## Bus: what the card negotiated with the host

Code: `sdcheck/checks/bus.py`

**Source:**
- Linux: `/sys/kernel/debug/<host>/ios` (debugfs, root), read right after a 1 MiB read that wakes
  the card. Also the last `<host>: new … card at address` line from `dmesg`.
- macOS: the `AppleSDXCSlot` IORegistry entry (`Speed Mode`, `Calculated Clock Frequency (MHz)`,
  `Bus Width`).

**Why it matters (article, "Poking the Card Lightly"):** the card decides which bus modes it offers.
A genuine UHS-I card switches to 1.8 V signalling and runs SDR50/SDR104 (up to 208 MHz, ~104 MB/s)
on a capable host. The article's fake, sold as "120 MB/s", stayed at `sd high-speed`, 50 MHz,
3.3 V: a hard ceiling of 25 MB/s.

| Article | timing spec | clock | signal voltage |
|---|---|---|---|
| fake | 2 (sd high-speed) | 50 MHz | 3.30 V |
| genuine | 6 (sd uhs SDR104) | 205 MHz | 1.80 V |

**Bus ceiling** = clock × bus width / 8 (× 2 for DDR50). 50 MHz × 4 bit = 25 MB/s; 208 MHz × 4 bit = 104 MB/s.

**"Claims UHS"** is true if `--claimed-speed` > 25 MB/s, or the card's own SSR reports a UHS speed
grade (U1/U3), or a video class ≥ V30.

| Severity | Finding | Rule |
|---|---|---|
| INFO | Kernel: … / Host: … | The `dmesg` line (Linux) or a summary of the slot (macOS) |
| PASS | Negotiated UHS-I: … | timing spec is SDR12/SDR25/SDR50/SDR104/DDR50 |
| WARN | Only sd high-speed …, but [claim] | Not UHS, and the card claims UHS (see above) |
| INFO | Negotiated … | Not UHS, and nothing claims UHS |
| PASS / WARN | Kernel reports a … card | Fallback when `ios` can't be read: parsed from `dmesg` ("UHS-I speed …" vs. "high speed") |
| SKIP | Cannot read bus state from debugfs | Not root, or debugfs not mounted (`sudo mount -t debugfs none /sys/kernel/debug`) |
| SKIP | Card was powered down … | `ios` shows power off / 0 Hz even after the wake-up read |
| SKIP | Bus mode not visible through a USB card reader | The card isn't on a native SD host |

**Caveat:** if the host or reader itself doesn't support UHS-I, every card shows "high-speed", and the
WARN is meaningless. The finding says so.

---

## CID: who the card says made it

Code: `sdcheck/checks/cid.py`, `sdcheck/manfid.py`

**Source:**
- Linux: `/sys/block/mmcblkN/device/{name,manfid,oemid,serial,date,hwrev,fwrev}`, and the raw `cid`.
- macOS: `Card Characteristics` in the `AppleSDXCSlot` IORegistry entry. `Application ID` is the OEM
  ID, `Product Revision Level` "8.0" is hwrev.fwrev, and the serial is sign-extended to 64 bits, so
  sdcheck masks it to 32.

**Article values ("The registers"):**

| | name | manfid | oemid | serial | date |
|---|---|---|---|---|---|
| fake | `asdfg` | 0x000005 | 0x000c | 0x00000012 | 01/2025 |
| genuine SanDisk | `SN128` | 0x000003 | 0x5344 ("SD") | 0x1630db5a | 07/2021 |

| Severity | Finding | Rule |
|---|---|---|
| INFO | name=… manfid=… … | All the CID fields, for the record |
| FAIL | Manufacturer/OEM pair … is a known counterfeit signature | The (manfid, oemid) pair is marked `knockoff` in `manfid.py`, e.g. 0x05/0x000c (the article's fake), 0x00/0x0000, 0xfe/0x3432 |
| FAIL | Claims manufacturer … but OEM ID … does not match | The manufacturer always uses one OEM ID, and this isn't it: SanDisk 0x03 → 0x5344 "SD", Kioxia/Toshiba 0x02 → 0x544d "TM", Samsung 0x1b → 0x534d "SM" |
| PASS | Manufacturer: … | Known (manfid, oemid) pair |
| WARN | Manufacturer … known, but with an unusual OEM ID | manfid in the table, but not with this oemid |
| WARN | Unknown manufacturer ID … | manfid not in the table. Common for no-name and fake cards. |
| FAIL | Product name … is a known fake-card name | Name in `FAKE_NAMES`: `asdfg` (the keyboard's home row) |
| WARN | Product name … is a placeholder / not meaningful | Name in `GENERIC_NAMES` (`SDABC`, `00000`, `SD`, `APP SD`, `CARD`), or not 1–5 printable ASCII characters |
| PASS | Product name … matches the reported capacity | The name contains a standard size (e.g. `SC16G` → 16, `SN128` → 128), and announced/size is within 0.85–1.05 |
| WARN | Product name … suggests N GB, but card reports … | Same, but outside 0.85–1.05. Fakes often keep the CID of the small card they really are, or copy a real card's CID. |
| WARN | Serial number … is implausibly small | serial < 0x10000. Genuine serials are random-looking 32-bit numbers. |
| FAIL | Manufacturing date … is in the future | Later than the current month |
| WARN | Manufacturing date … looks unset | Month 0 or year ≤ 2000 |
| WARN | SDXC-size card dated …, before SDXC existed | > 32 GiB and dated before 2009 |
| PASS | CID checksum (CRC7) is valid | The CRC7 stored in the raw CID matches the one computed over the first 15 bytes |
| WARN | CID checksum mismatch | It doesn't. A sloppy or hand-edited CID. |
| INFO | CID checksum not available | The stored CRC is 0: the host strips it (e.g. Realtek rtsx on Linux) |
| SKIP | Card registers are hidden behind the USB card reader | Not a native SD host |

The table in `manfid.py` comes from Matt Cole's survey, <https://www.bahjeez.com/sd-card-manufacturer-ids/>,
which the article cites.

---

## Reported capacity: what the card announces

Code: `sdcheck/checks/capacity.py`, `sdcheck/registers.py`

**Source:** the block device size (Linux `/sys/block/…/size` × 512, macOS `diskutil info`), and on
Linux the raw `csd`, `scr` and `ssr` registers.

**Why it matters (article):** the fake announced 2,097,152,000 sectors = 1,073,741,824,000 bytes =
exactly 1000 GiB. A genuine "1 TB" card is sold in decimal units and reports slightly *less* than
10¹² bytes (≈ 931 GiB), because some space is reserved. The forger picked a round binary number so
the OS would show "1000 GB".

**Nominal size:** the marketed size (decimal GB) closest to the announced size on a log scale,
from 1, 2, 4, 8, 16, 32, 64, 128, 256, 400, 512, 1000, 1500, 2000.

| Severity | Finding | Rule |
|---|---|---|
| INFO | Card announces … bytes = … GB = … GiB | Always |
| PASS | Looks like a normal N GB card | 0.88 ≤ announced / (N × 10⁹) ≤ 1.0 |
| WARN | Announces more than a full decimal N GB | ratio > 1.0. A genuine card never reports more than its decimal size. |
| INFO | Unusually small for an N GB card | ratio < 0.88 |
| WARN | Size is an exact round N GiB | size is a multiple of 2³⁰ and ≥ 64 GiB. Real flash geometry (CSD in 512 KiB units) rarely lands exactly on a GiB, and a forged CSD often does. |
| PASS / WARN | Announced size matches / is …% of the claimed … | Only with `--claimed-capacity`. WARN if announced / claimed > 1.0 or < 0.9. |
| INFO | CSD vN: SDSC/SDHC/SDXC/SDUC, … bytes | Decoded from the CSD: v1 → SDSC, v2 → SDHC (≤ 32 GiB) or SDXC, v3 → SDUC |
| WARN | CSD capacity differs from the block device size | Differs by more than 1 MiB |
| INFO | SCR: SD spec …, security … | Decoded from the SCR |
| WARN | SDXC capacity, but SCR declares SDHC-era (v2.00) security | CSD says > 32 GiB, but `SD_SECURITY` = 3. A genuine SDXC card declares 4 (SDXC, v3.xx). This suggests the capacity register was reprogrammed on a smaller SDHC card. |
| INFO | SDHC capacity with SDXC security version | Unusual but harmless |
| INFO | Protected (secure) area: N MiB | From the SSR. Not part of the user capacity. |
| WARN | Device reports zero size | No card, or a dead card |

---

## Real capacity: what the card can really store (`--destructive` only)

Code: `sdcheck/checks/f3.py`, `sdcheck/checks/probe.py`

**Source:** `f3probe --destructive --time-ops <dev>` (Linux, if installed), or the built-in probe
(macOS, or `--probe builtin`). See the [README](../README.md#the-built-in-capacity-probe) for how the
built-in probe works.

**Why it matters (article, "The Assay"):** the card's registers can say anything. Only writing data
and reading it back shows the truth. The article's fake: f3probe reported "counterfeit of type limbo",
31.98 GB usable of 1000 GB announced, so about 1/30 of the claimed capacity.

Counterfeit types:

| Type | Behaviour |
|---|---|
| limbo | Writes beyond the real capacity are silently discarded |
| wraparound | Addresses beyond the real capacity alias onto lower addresses, overwriting other data, e.g. the filesystem at the start of the card |
| chain | Several wraparound regions chained together (f3probe only) |
| damaged | Even the low addresses lose data: a broken card, or a tiny real capacity |

| Severity | Finding | Rule |
|---|---|---|
| PASS | f3probe: the real thing … / Built-in probe: the real thing … | Every probe sample read back correctly |
| FAIL | COUNTERFEIT (type): only X usable of Y announced | Data is lost from some address below the announced capacity. The usable size is the last good address (f3probe: exact; built-in probe: within 64 MiB). |
| WARN | Could not interpret f3probe output | Unknown f3 version or an error. The raw output is in the detail and in `--json`. |
| SKIP | Not run: … requires writing to the card (--destructive) | Default |
| SKIP | f3probe not installed | `--probe f3` without f3 |

A FAIL here makes the verdict **COUNTERFEIT** regardless of everything else.

---

## Speed

Code: `sdcheck/checks/speed.py`

**Source:**
- **Read:** `--read-mb` MiB (default 256) read sequentially from the start of the card. Linux uses
  `O_DIRECT` with 4 MiB requests; macOS uses `/dev/rdiskN` + `F_NOCACHE` with 1 MiB requests. A
  warm-up read comes first. The read test runs without `--destructive`, because it doesn't write.
- **Write** (`--destructive` only): `--write-mb` MiB of random data, then `fsync`. With the built-in
  probe, its cache-flush write is the write test.
- **Claimed grades:** the card's SD Status register (SSR): speed class, UHS speed grade, video speed
  class, application class. On macOS only the speed class is available.

**Why it matters (article, "The Intrinsic Value"):** "Not only does the card not have the reported
capacity, but it is also a slower card." The minimum write speeds the grades promise: Class 2/4/6/10 →
2/4/6/10 MB/s, U1 → 10, U3 → 30, V6/V10/V30/V60/V90 → 6/10/30/60/90 MB/s.

| Severity | Finding | Rule |
|---|---|---|
| INFO | Card's SD Status register claims: … | The grades the card declares |
| INFO | Sequential read: X MB/s …, bus ceiling ~Y MB/s | Always, when the read test runs |
| WARN | … far below the claimed N MB/s | Read < 50% of `--claimed-speed`. Vendors quote best-case reads, but less than half is a red flag. |
| PASS | Sequential write: … meets its … rating | Write ≥ the highest minimum promised by the grades |
| WARN | Sequential write: … below its own … rating | Write < that minimum |
| INFO | Sequential write: X MB/s | The card declares no grades |
| SKIP | Read test not run (needs root) / Write test not run (needs --destructive) / Read test failed | |

**Caveats:** read speed is capped by the bus (~104 MB/s for UHS-I SDR104) and by the reader. Cards
sold as "170/200 MB/s" need a proprietary reader to get there, so measuring less isn't a sign of a
fake, and sdcheck doesn't flag it unless the read is below half of `--claimed-speed`. If you're
testing such a card, pass the claimed speed for your reader's mode (≤ 104), or leave it out.
