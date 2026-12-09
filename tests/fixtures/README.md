# Test fixtures

| File | Source |
|---|---|
| `fake_ios.txt`, `fake_f3probe.txt` | The counterfeit "SanDisk 1 TB" card, as quoted in the Crow Solutions article "Anatomy of a Counterfeit" (2026-12-02) |
| `genuine_ios.txt`, `genuine_f3probe.txt` | The article's genuine SanDisk Extreme 128 GB card |
| `macos_sc16g_ioreg.plist` | `ioreg -r -c AppleSDXCSlot -a` with a real SanDisk SC16G (16 GB) in a MacBook Pro M2 Max built-in reader |
| `macos_sc16g_diskutil.plist` | `diskutil info -plist` for the same card |

The article's CID values (fake and genuine) and the real SC16G's Linux registers (read from a Dell's
built-in Realtek slot) are inline in `tests/test_checks.py`.
