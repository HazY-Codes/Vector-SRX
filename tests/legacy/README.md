# Legacy `android.uid.system` Shared-UID Guard Host Tests

`run_tests.py` compiles production `LegacyDelegateImpl.java` and `XposedBridge.java` on the host and verifies the Samsung One UI 8.5/9 shared-UID probe hotfix:

```bash
python3 tests/legacy/run_tests.py --jdk "$JAVA_HOME" --sdk "$ANDROID_HOME"
```

Covers:
1. `LegacyDelegateImpl.processLegacyHook` bypasses `beforeHookedMethod`/`afterHookedMethod` exclusively for `getApplicationInfoAsUser("android.uid.system", ...)` while propagating `NameNotFoundException` via `sneakyThrow`.
2. Normal package lookups, other method names, and empty argument arrays continue to dispatch through `LegacyApiSupport`.
3. `XposedBridge.log(Throwable)` suppresses only `PackageManager$NameNotFoundException("android.uid.system")` and continues logging all other throwables.
