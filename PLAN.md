# sdcheck — SD card counterfeit checker

> Historical planning document, kept as a log. User documentation is in README.md; internals in
> docs/DEVELOPMENT.md.

## Context
Implement one CLI tool that runs every *automatable* test from the Crow Solutions article
"Anatomy of a Counterfeit" (fetched as markdown from
`https://crowsolutions.io/articles/posts/2026-12-02-anatomy-of-a-counterfeit/post.md`) and prints an
analysis/verdict. New project in `/Users/inbar/git/sdcheck` (currently empty except `.claude/`), with a
private GitHub repo `inbarraz/sdcheck` (gh is authenticated).

Decisions: Python 3 (stdlib only), wrap `f3probe` for capacity, destructive tests opt-in behind
`--destructive` + typed confirmation. Platform: Linux full, macOS subset (see "Where to run" below).

## Where to run
Recommendation: **write the code + create the repo here on the Mac now, then do live validation on
Ubuntu, then come back for the macOS subset.** The code can be developed and unit-tested anywhere,
because the parsers are tested against the verbatim fake/genuine outputs quoted in the article. Only
live validation needs the hardware. Ubuntu is only useful for that if it has a **native SD slot**
(the device shows up as `/dev/mmcblkN`). A USB reader on Ubuntu hides CID/ios the same way it does on
the Mac.

## Tests (mapped to the article)
| # | Test | Source (Linux) | Fake signal | Platform |
|---|------|----------------|-------------|----------|
| 1 | Bus negotiation | `/sys/kernel/debug/mmcX/ios` (needs root + debugfs); fallback: last `dmesg` "new ... card" line | timing spec `sd high-speed`/50 MHz/3.3 V while the card claims UHS (120 MB/s class), vs `sd uhs SDR104`, ~200 MHz, 1.8 V | Linux native |
| 2 | CID registers | `/sys/block/mmcblkN/device/{name,manfid,oemid,serial,date,fwrev,hwrev,type}` (+ raw `cid`, `csd`, `scr`) | name `asdfg`; manfid not in the known-manufacturer table; oemid not consistent with manfid (SanDisk 0x03 ↔ 0x5344 "SD"); tiny/sequential serial (e.g. 0x12); name doesn't look like the vendor pattern (SanDisk `SNxxx`, capacity in name vs reported size) | Linux native |
| 3 | Reported capacity sanity | `/sys/block/.../size` ×512, `lsblk -b` | size is an exact round binary figure (e.g. 1000 GiB = 2^30·1000) instead of a decimal-marketed size (~931 GiB for 1 TB); capacity vs. SD class (SDHC ≤32 GB, SDXC >32 GB; CSD version) | Linux + macOS (`diskutil info -plist`) |
| 4 | Real capacity (destructive) | `f3probe --destructive --time-ops <dev>` → parse "Good news"/"Bad news ... type X", usable vs announced size, suggested `f3fix` cmd | type limbo/wraparound/chain, usable ≪ announced | Linux + macOS (f3 builds on mac) |
| 5 | Sequential speed (read non-destructive; write only with `--destructive`) | O_DIRECT reads (Linux) / `F_NOCACHE` raw `/dev/rdiskN` (macOS), N×64 MiB | measured MB/s far below the bus ceiling/packaging claim; cross-check against the ios clock (50 MHz×4 bit ≈ 25 MB/s cap) | both |
| — | Packaging/markings (model no., UPC, card print) | — | printed as a manual checklist at the end of the report (not automatable) | — |

The user may pass `--claimed-capacity 1T` / `--claimed-speed 120` (packaging values) to sharpen
the analysis. Otherwise the reported values are used.

## Layout
```
sdcheck/
  sdcheck.py              # entry point (also `python3 -m sdcheck`)
  sdcheck/
    __init__.py
    cli.py                # argparse, device selection/autodetect, root check, confirmation
    platform_linux.py     # sysfs/debugfs/dmesg readers, device resolution (mmcblk vs sdX/USB)
    platform_macos.py     # diskutil plist parsing, rdisk handling, unmount
    checks/
      bus.py              # parse ios + dmesg → findings
      cid.py              # CID field analysis; raw CID/CSD decode (CSD v1/v2/v3 capacity)
      capacity.py         # reported-size sanity
      f3.py               # run + parse f3probe
      speed.py            # read/write throughput
    manfid.py             # known manufacturer/OEM ID table (from bahjeez list referenced in article)
    report.py             # Finding(severity PASS/WARN/FAIL/SKIP, title, evidence, explanation); verdict
  tests/                  # unittest; fixtures = verbatim fake & genuine outputs from the article
  README.md  LICENSE(MIT?)  .gitignore
```
Each check returns `Finding`s; checks that can't run (no root, USB reader, macOS, no f3) return SKIP with
the reason, so one command always runs. Final verdict: GENUINE-LOOKING / SUSPICIOUS / COUNTERFEIT, plus
the f3fix suggestion when relevant. `--json` gives machine-readable output.

Safety: refuse to run destructive tests on a device that holds a mounted root/system filesystem; on
macOS refuse `disk0`/internal disks; require the user to type the device name; unmount before raw I/O.

## Steps
1. `git init`, scaffold the files above, README (usage, what each test means, credit + link to the article).
2. Implement the checks + report. Unit tests use the article's fixtures (fake: `asdfg`/0x05/0x000c/0x12,
   ios 50 MHz high-speed, f3 limbo 31.98 GB/1000 GB. Genuine: SN128/0x03/0x5344, SDR104, f3 "real thing").
3. Commit, `gh repo create inbarraz/sdcheck --private --source . --push`.
4. Live validation on Ubuntu (native slot), then on the Mac (USB/built-in reader subset).

## Verification
- `python3 -m unittest` passes: the fake fixtures → COUNTERFEIT, the genuine fixtures → GENUINE-LOOKING.
- On the Mac now: `sudo ./sdcheck.py` lists candidate removable disks. A non-destructive run on a real
  card shows the capacity/speed findings and SKIPs the register tests with an explanation.
- On Ubuntu: a full run on a known-good card produces no FAIL. `--destructive` on a scratch card runs f3probe.

## Status (2026-12-09)
- Linux implementation done: `sdcheck/` (checks in `sdcheck/checks/`), 23 unit tests on the article's fixtures.
- Validated live on the Dell (Ubuntu 24.04, Realtek rtsx slot, SanDisk SC16G 16 GB): read-only + `--destructive`
  runs -> GENUINE-LOOKING, f3probe "real thing" in 2'40".
- Deviations from the plan above: one flat `platform_linux.py` + `registers.py` (CID/CSD/SCR/SSR decoders);
  extra checks beyond the article (CID CRC7, SCR security vs SDXC, SSR speed-class vs measured write speed).
- Not yet tested against an actual counterfeit card (only the article's quoted outputs).
- macOS done (2026-12-09): `platform_macos.py` (diskutil + `ioreg AppleSDXCSlot`: CID fields, speed mode, clock),
  built-in capacity probe `checks/probe.py` (f3probe is Linux-only). Validated on an Apple Silicon Mac's built-in
  reader with the SC16G: probe "real thing" in 23 s, write 13.5 MB/s, read 91.9 MB/s (1 MiB requests on macOS;
  4 MiB requests are ~2x slower there).
