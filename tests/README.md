# Vector-SRX Host Verification & Regression Suites (`tests/`)

Automated host-side verification scripts safe for both desktop Linux and Android/Termux build environments. None of the suites modify device mounts or require a rooted device to run.

## Primary Entry Point (`verify_local.py`)

```bash
python3 tests/verify_local.py            # Run all static guards, translations, host tests, and live release checks
python3 tests/verify_local.py --offline  # Skip live GitHub API calls (used by CI) while keeping offline metadata guards
python3 tests/verify_local.py --ci       # Also query latest GitHub Actions Core run status on `main`
```

`tests/verify_local.py` executes:
1. **Submodule Gitlinks & Checkout:** Confirms every `.gitmodules` path is registered as a `160000` gitlink and populated on disk.
2. **Repository Hygiene:** Rejects tracked `.agents/`, `.harness/`, or `local.properties` files in Git.
3. **CMake 4.x & Zygisk Export Map Guards:** Verifies C++23 module-scan disable flags (`CMAKE_CXX_MODULE_STD=OFF`, `CMAKE_CXX_SCAN_FOR_MODULES=OFF`, `FMT_MODULE=OFF`) in `build.gradle.kts` / `external/CMakeLists.txt`, requires a valid `zygisk.exports.map` `-Wl,--version-script=` block, and checks exported symbols against comment-stripped `zygisk/src/main/cpp/**/*.cpp`.
4. **Shell & Module Packaging Guards:** Verifies `zygisk/module/customize.sh` does not binary-patch `daemon.apk` with `sed -i`, generates `dex2oat.token`, and extracts `webroot/index.html` plus all `zygisk/module/webroot/` assets, checks `zygisk/module/daemon` startup logging, ensures `build.gradle.kts` does not freeze `versionCode` on `origin/master`, and ensures `zygisk/build.gradle.kts` packages `LICENSE` and `NOTICE.md`.
5. **Translation Validation:** Runs `manager/tools/check_translations.py` on `manager/src/main/res` and `daemon/src/main/res`.
6. **Seven Host Regression Suites** (listed below).
7. **Release Metadata Consistency:** Validates `zygisk/update.json` and `zygisk/module/module.prop` (`id=zygisk_vector` and matching branch) offline, and unless `--offline` is passed cross-checks against the live GitHub release assets, `module.prop` `versionCode`/`version`, and `.default_branch` via `curl`.

## Test Suites

| Suite | Runner | Focus |
| :--- | :--- | :--- |
| [logging](./logging/README.md) | `python3 tests/logging/run_tests.py` | `LogToAndroid` truncation bounds, `Logcat::FastWrite` clamping, ARM64 `ResolveOEMVeneer` unwrapping (ASan/UBSan when available) |
| [policy](./policy/README.md) | `python3 tests/policy/run_tests.py` | `art_inline_hook_cleanup.cpp`, `InlineHookProcessPolicy`, and `"android"` -> `"system"` `staticScope` normalization |
| [legacy](./legacy/README.md) | `python3 tests/legacy/run_tests.py` | Samsung One UI `android.uid.system` probe bypass and targeted `XposedBridge.log` suppression |
| [softreboot](./softreboot/README.md) | `python3 tests/softreboot/run_tests.py` | `post-fs-data.sh`, `service.sh`, `daemon`, and `emulated-soft-reboot.sh` under POSIX `sh` and BusyBox `ash` |
| [assistant](./assistant/README.md) | `python3 tests/assistant/run_tests.py` | Zygisk-Assistant `/proc/self/mountinfo` parsing, multi-root device resolution, and OverlayFS (`lowerdir`/`lowerdir+`/`datadir+`) unmount policy |
| [lateinject](./lateinject/README.md) | `python3 tests/lateinject/run_tests.py` | End-to-end `Main.kt` -> `Startup.java` -> `VectorStartup.kt` -> `SystemServerHookers.kt` -> `ParasiticManagerSystemHooker.kt` late-inject ordering, ClassLoader selection, and hook idempotency |
| [webui](./webui/README.md) | `python3 tests/webui/run_tests.py` | KernelSU/APatch WebUI (`zygisk/module/webroot/`) packaging parity, Stock Universal Dynamic Theming v3.0.0 & accessibility assertions, DOM/eval security guards, and Node.js unit tests (`app.js`, `theme.js`) |
