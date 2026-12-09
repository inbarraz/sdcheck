# Development guide

## Layout

```
sdcheck.py                  launcher: sudo ./sdcheck.py ... (adds the repo to sys.path)
sdcheck/
  __main__.py               python3 -m sdcheck
  cli.py                    argument parsing, device selection, orchestration, safety, hints
  report.py                 Finding, Report, verdict rules, text and JSON rendering
  platform_linux.py         facts from sysfs, debugfs (ios), dmesg, lsblk; unmount
  platform_macos.py         facts from diskutil and the AppleSDXCSlot IORegistry entry; unmount
  registers.py              bit-level decoders: CID (+CRC7), CSD v1/v2/v3, SCR, SSR
  manfid.py                 manufacturer/OEM ID table, fake and placeholder product names
  checks/
    bus.py                  negotiated bus mode vs. what the card claims
    cid.py                  card identity
    capacity.py             announced size sanity, CSD/SCR consistency
    f3.py                   run and parse f3probe
    probe.py                built-in destructive capacity probe
    speed.py                O_DIRECT / F_NOCACHE read and write tests; open_dev()
tests/
  test_checks.py            registers, every check, verdicts (article fixtures + a real card)
  test_probe_macos.py       built-in probe against simulated cards; macOS IORegistry parsing
  fixtures/                 see fixtures/README.md
docs/
  CHECKS.md                 every finding and rule
  DEVELOPMENT.md            this file
PLAN.md                     the original plan and status log
```

## Data flow

```
cli.main
 ├─ pick the platform module (platform_linux or platform_macos), by sys.platform
 ├─ L.resolve_device(arg) / L.candidate_devices()  -> kernel name: mmcblk0, sdb, disk4
 ├─ L.collect(kname, wake)                          -> facts (dict, below)
 ├─ bus.analyze, cid.analyze, capacity.analyze      -> Findings (pure functions of facts)
 ├─ --destructive: confirm -> L.unmount_all -> f3 (run, parse, analyze) or probe.Prober.run -> Findings
 ├─ speed.read_test / write_test -> speed.analyze   -> Findings
 └─ render_text / render_json; exit code from Report.verdict()
```

The checks never do I/O themselves, except `f3`, `probe` and `speed`. Everything they look at is in
`facts`, so they are tested by building `facts` dictionaries by hand.

## Platform module interface

Both `platform_linux.py` and `platform_macos.py` provide:

| Name | Purpose |
|---|---|
| `DeviceError` | Exception for "no such device", "refusing to touch …", etc. |
| `resolve_device(arg) -> str` | Path or name, including partitions and `rdiskN`, → whole-disk kernel name |
| `candidate_devices() -> list[str]` | SD cards and removable disks, for auto-detection |
| `raw_path(kname) -> str` | Node to do unbuffered I/O on (`/dev/mmcblk0`, `/dev/rdisk4`) |
| `collect(kname, wake=None) -> dict` | The facts. `wake()` is called before reading the bus state on Linux. |
| `unmount_all(facts)` | Safety checks, then unmount every partition of the card |

To add a platform, implement these and map the platform's sources onto the facts below.

## The `facts` dictionary

| Key | Type | Linux source | macOS source |
|---|---|---|---|
| `kname`, `dev` | str | `mmcblk0`, `/dev/mmcblk0` | `disk4`, `/dev/disk4` |
| `platform` | str | `"linux"` | `"macos"` |
| `kind` | str | `"mmc"` native SD host; `"usb"` / `"other"` | `"mmc"` AppleSDXC with card info; else `"usb"` |
| `size_bytes` | int | `/sys/block/X/size` × 512 | `diskutil info` `Size` |
| `logical_block` | int | `queue/logical_block_size` | `DeviceBlockSize` |
| `lsblk` | list | `lsblk -J`: whole disk first, then partitions: `{name, size, label, mountpoints}` | Same shape, from `diskutil list -plist` |
| `sysfs` | dict of str | `device/{name,manfid,oemid,serial,date,fwrev,hwrev,type}` as the kernel prints them (`"0x000003"`, `"08/2018"`) | Built from `Card Characteristics` in the same format |
| `raw` | dict of hex str | `device/{cid,csd,scr,ssr,ocr}` | `{}` (not exposed) |
| `ssr` | dict | n/a (decoded from `raw["ssr"]` in cli) | `{"speed_class": N}` from `Speed Class` |
| `ios` | dict | `parse_ios()` of debugfs `ios`: `{"timing spec": (6, "sd uhs SDR104"), "clock": (Hz, ""), ...}` | Synthesized in the same shape from `Speed Mode`, clock, bus width |
| `host` | str | `mmc0` | `"AppleSDXC"` |
| `dmesg` | str | Last "new … card at address" line | A summary line of the slot |
| `f3probe`, `probe` | str / dict | Added after a destructive run | Same |

Only `kind == "mmc"` devices have `sysfs`, `raw`, `ios` and `dmesg`. The checks return SKIP for others.

## Findings and the verdict

`report.Finding(check, severity, title, detail="", evidence={})`. `check` is the report section
name. Findings print in the order they are added, grouped by section.

`Report.verdict()`:
1. A FAIL in "Real capacity" → COUNTERFEIT.
2. Any other FAIL → LIKELY COUNTERFEIT (the reason text depends on whether the capacity probe passed).
3. Any WARN → SUSPICIOUS.
4. Otherwise GENUINE-LOOKING (the reason text depends on whether the capacity was proven).

## Adding a check

1. Put the logic in `sdcheck/checks/<name>.py` as `analyze(facts, ...) -> list[Finding]`, with a
   module-level `CHECK = "<Section name>"`. Return SKIP with a reason when the data isn't there.
2. If it needs new data, add it to both platform `collect()` functions, using the same key and
   shape, or leave it out on a platform where it doesn't exist.
3. Call it from `cli.main` in the right place in the report order.
4. Add tests in `tests/test_checks.py`: at least one genuine case without WARN/FAIL and one fake case.
5. Document the rule in [CHECKS.md](CHECKS.md) and, if it is user-visible, in the README.

Severity guideline: FAIL only for something a genuine card can't do (a known fake signature, a date
in the future, data loss). WARN for unusual-but-possible. INFO for facts.

## Tests

```sh
python3 -m unittest -v
```

- No hardware or root needed. The tests also run on Linux (the Dell) and macOS.
- `tests/test_checks.py` uses the article's quoted outputs (`fixtures/fake_*`, `fixtures/genuine_*`)
  and the registers of a real SanDisk SC16G read on Linux.
- `tests/test_probe_macos.py`:
  - `FakeCard` subclasses `probe.Prober` and overrides its I/O primitives (`open`, `close`, `pwrite`,
    `pread`, `sync`) with an in-memory card that is genuine, **limbo** or **wraparound**. The tests
    check that the probe classifies each card correctly and finds the boundary within 64 MiB.
  - The macOS tests parse a captured `ioreg -r -c AppleSDXCSlot -a` plist.

Capturing new fixtures:

```sh
# Linux
for f in name manfid oemid serial date fwrev hwrev type cid csd scr ssr ocr; do
  printf '%s %s\n' $f "$(cat /sys/block/mmcblk0/device/$f)"; done
sudo dd if=/dev/mmcblk0 of=/dev/null bs=1M count=8 iflag=direct status=none   # wake the card
sudo cat /sys/kernel/debug/mmc0/ios
# macOS
ioreg -r -c AppleSDXCSlot -a > tests/fixtures/macos_<card>_ioreg.plist
diskutil info -plist diskN > tests/fixtures/macos_<card>_diskutil.plist
```

## Manual test procedure

Use a card whose contents you don't need.

```sh
./sdcheck.py                                          # non-root: what runs without sudo
sudo ./sdcheck.py <dev>                               # read-only, full
sudo ./sdcheck.py <dev> --destructive --yes           # Linux: f3probe
sudo ./sdcheck.py <dev> --destructive --yes --probe builtin   # compare with f3probe
sudo ./sdcheck.py <dev> --json | python3 -m json.tool
```

Then reformat the card (the "Next steps" line shows how).

Results so far (SanDisk SC16G, 16 GB, Class 10):

| Host | Bus | Read | Write | Capacity |
|---|---|---|---|---|
| Dell, Ubuntu 24.04, Realtek rtsx | SDR104 208 MHz | 84 MB/s | 13.3 MB/s | f3probe: real thing, 2'40" |
| MacBook Pro M2 Max, macOS 26.7, AppleSDXC | SDR104 200 MHz | 92 MB/s | 13.5 MB/s | built-in: real thing, 23 s |

## Platform gotchas found along the way

- **Linux, idle power-down:** debugfs `ios` reads "power mode 0 (off), 0 Hz" when the card is idle.
  A read from the device just before brings it back to its real values (`speed.wake`).
- **Linux, Realtek rtsx:** the CRC7 byte of the CID reads as 0, so the checksum can't be verified.
  The debugfs `caps`/`caps2` files are not readable even as root (kernel lockdown), so the host's
  capabilities are unknown.
- **macOS, raw vs. buffered:** `/dev/diskN` is buffered and read at ~31 MB/s on a card that does
  ~90 MB/s via `/dev/rdiskN`. Always use `raw_path()` for I/O.
- **macOS, request size:** AppleSDXC is about twice as fast with 1 MiB requests as with 4 MiB ones,
  so `speed.CHUNK` is 1 MiB on macOS.
- **macOS, serial number:** IORegistry stores it sign-extended (`18446744073112130232` =
  `0xFFFFFFFFDC6412B8`), so it's masked to 32 bits.
- **macOS, product name:** `system_profiler SPCardReaderDataType` shows `SDSC16G`, which is the OEM
  ID ("SD") prepended to the real name. sdcheck uses the IORegistry, which has the bare `SC16G`.
- **macOS, f3:** Homebrew's `f3` only installs `f3read`/`f3write`. f3probe is Linux-only.
