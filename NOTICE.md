# Modification & Attribution Notice (GPL-3.0 Section 5)

**Vector-SRX** (`HazY-Codes/Vector-SRX`) is a modified derivative work distributed under the terms of the **GNU General Public License v3.0 (GPL-3.0)**.

It is an independent community continuation and is **not** an official release of `JingMatrix/Vector` or `byemaxx/Vector-SR`. All original copyrights remain with their respective authors.

## Vector-SRX Modification Log (GPL-3.0 Section 5(a))

* **2026-11-24:** Initial Vector-SRX synthesis — forward-ported `byemaxx/Vector-SR` soft-reboot ownership/lease recovery, dual-namespace `dex2oat` wrapper hardening, ART inline-hook invalidation policy, `JingMatrix/Vector` community PRs, and `peppicry/Vector-SR-S24U-Hotfix` onto `JingMatrix/Vector`.
* **2026-12-03 – 2026-12-08:** Rebased onto upstream `JingMatrix/Vector` `7afa2b83` (`v2.2 / canary-3120`), adding Android 17 daemon startup & dual-service IPC rendezvous (`serial` / `serial_vector`), opt-in Zygisk-Assistant root-mount hiding (`zygisk/src/main/cpp/assistant.{h,cpp}`), hardened late-inject `system_server` initialization & idempotent parasitic hooks (`Main.kt`, `SystemServerHookers.kt`), host regression suites (`tests/`), and CI/default branch alignment to `main`.

## Upstream Provenance & Attributed Sources

1. **Primary Upstream Baseline — [`JingMatrix/Vector`](https://github.com/JingMatrix/Vector)**
   * Baseline commit: `7afa2b83` (`v2.2 / canary-3120`, 2026-11-30) — LSPlant rebase onto upstream with `SetStatus` init race fix & Android T+ `kAccMemorySharedMethod` fix, `libxposed-service` `102.0.1` Direct Boot aware provider, Compose BOM `2026.11.01` / `compileSdk 37.2`, Gradle `9.9.3`, AGP `9.5.3`. (Upstream `v2.2` release tag: `88f8e1fa`, 2026-08-04.)
   * License: GPL-3.0
   * Also incorporates unmerged upstream PR `JingMatrix/Vector#579` (`3c46968c` by JingMatrix: ARM64 OEM `libart.so` inline-hook veneer unwrapping).

2. **Soft-Restart & Runtime Recovery — [`byemaxx/Vector-SR`](https://github.com/byemaxx/Vector-SR)**
   * Reference branches: `master` (`45d20109`, 2026-11-12) and `merge_upstream_manager` (`7065a816`, 2026-08-08)
   * License: GPL-3.0
   * Ported/adapted components (2026-11-24):
     * Active daemon reinjection owner persistence, PID-reuse verification (extended for `vectord` and `lspd`), and split-brain restart lease locking (`FileSystem.kt`, `VectorDaemon.kt`).
     * Dual-namespace (`daemon` + `init`) `dex2oat` wrapper mount/unmount recovery, stock compiler inode verification, optional debug compiler (`dex2oatd`) handling, and failure-only `--inline-max-code-units=0` property fallback (`Dex2OatServer.kt`, `daemon/src/main/jni/dex2oat.cpp`).
     * Thread-safe `ManagerGuard` replacement/invalidation (`ManagerService.kt`), prioritized Vector handshake transactions (`SystemServerService.kt`), 20-second Zygisk `system_server` rendezvous retry window (`ipc_bridge.cpp`), Android 16 vendor `linkToDeath` specialization resilience (`VectorServiceClient.kt`), `.dynsym` export hiding (`zygisk/src/main/cpp/CMakeLists.txt`), and truncated `fmt::format_to_n` null-termination fix (`native/include/common/logging.h`).

3. **Upstream Community Pull Requests Integrated (2026-11-24)**
   * `JingMatrix/Vector#1008` (`XR-stb`): PID-scoped `VECTOR_DEX2OAT_WRAPPER_PID` recursive wrapper execution guard (`dex2oat/src/main/cpp/dex2oat.cpp`).
   * `JingMatrix/Vector#1012` (`bartasc4`): KernelSU emulated soft-reboot daemon and stale compiler mount cleanup (`emulated-soft-reboot.sh`, `post-fs-data.sh`, adapted for `vectord`/`lspd` and bind-mounted/unshadowed resource-cache states).
   * `JingMatrix/Vector#1013` (`bartasc4` / `lzup333` / `byemaxx`): Central per-app ART inline-hook invalidation policy, native Dobby executable-page restoration (`art_inline_hook_cleanup.cpp`), and Jetpack Compose Manager picker UI (`InlineHookInvalidationPicker.kt`).
   * `JingMatrix/Vector#1017` & `#1018` (`bartasc4`): Live `system_server` re-attachment after daemon restart (`IVectorDaemon.reconnectSystemModule`, `BridgeService.kt`) and API 102 hot-reload DEX/callback resource cleanup.
   * `JingMatrix/Vector#1103` & `#1104` (`McTr0`): Private mount-namespace verification (`VECTOR_SHADOW_OK=1`) before shadowing `/data/resource-cache` (`service.sh`, `daemon`) and `android`/`system` framework scope normalization (`ModuleDatabase.kt`, `ConfigCache.kt`, `VectorService.kt`).

4. **Samsung One UI 8.5 / 9 Shared-UID Hotfix — [`peppicry/Vector-SR-S24U-Hotfix`](https://github.com/peppicry/Vector-SR-S24U-Hotfix)**
   * License: GPL-3.0
   * Ported `android.uid.system` pseudo-package lookup bypass in `LegacyDelegateImpl.java` and `XposedBridge.java`.

5. **Root-Mount Hiding — [`snake-4/Zygisk-Assistant`](https://github.com/snake-4/Zygisk-Assistant)**
   * License: MIT, Copyright (c) 2024 snake-4 (compatible with GPL-3.0; copyright, permission, and warranty notice retained verbatim below).
   * Ported/adapted (opt-in, off by default; enabled when `/data/adb/vector/assistant` or `<module_dir>/assistant` exists): denylist-scoped mount-namespace isolation and detachment of `/data/adb`, `/debug_ramdisk`, device-relative bind-mount roots, and KSU/APatch/magisk/worker overlay/tmpfs mounts (`zygisk/src/main/cpp/assistant.{h,cpp}`). Not ported: `.bss` `had_error` reset, `ro.*` property serial reset, `/data` `errors=` remount, and the root companion.

```text
MIT License

Copyright (c) 2024 snake-4

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
