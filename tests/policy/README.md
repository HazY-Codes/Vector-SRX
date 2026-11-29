# ART Inline-Hook Policy & Scope Normalization Host Tests

`run_tests.py` exercises `native/src/core/art_inline_hook_cleanup.cpp`, `InlineHookProcessPolicy.kt`, and `ModuleDatabase.normalizeScopePackage` on the host:

```bash
python3 tests/policy/run_tests.py --jdk "$JAVA_HOME" --sdk "$ANDROID_HOME"
```

Covers:
1. `art_inline_hook_cleanup.cpp` disarmed/missing-`libart.so` fail-safe and 2-page file-backed `PT_LOAD` (`PF_X`) restoration preserving pre-Vector modified pages.
2. `InlineHookProcessPolicy` `system_server` exclusion (`uid == 1000 && processName == "system"`), `system:ui` virtual package matching, and exact UID + process matching (no prefix collisions).
3. `"android"` -> `"system"` `staticScope` normalization across `ModuleDatabase`, `FileSystem`, `CliHandler`, `ModuleAppService`, and `ModuleDetection`.
