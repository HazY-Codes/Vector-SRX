# Zygisk-Assistant Root-Mount Hiding Host Tests

`run_tests.py` compiles production `zygisk/src/main/cpp/assistant.cpp` (`-std=c++23 -Wall -Wextra -DVECTOR_ASSISTANT_HOST_TEST`, probing `-fsanitize=address,undefined` when supported) directly against the host C++ toolchain and verifies `/proc/self/mountinfo` parsing and unmount policy:

```bash
python3 tests/assistant/run_tests.py
```

Covers:
1. `ParseMountInfoLine` field extraction, octal unescaping (`\040`), optional fields before `-`, and malformed-line rejection.
2. `BuildDeviceRootMap` and `ResolveTrueRoots` multi-root device-relative resolution (ensuring Android 11+ `/data_mirror` mounts on the same block device never mask `/data`).
3. `ShouldUnmount` policy: `/data/adb` and `/debug_ramdisk` path-boundary matching (excluding `/data/adb_other`), `KSU`/`APatch`/`magisk`/`worker` overlay/tmpfs sources, OverlayFS `lowerdir`, `lowerdir+`, `datadir+`, `upperdir`, and `workdir` hidden-dir detection, and preservation of stock overlays and ordinary bind mounts.
