# Soft-Reboot & Mount-Namespace Shadow Host Tests

`run_tests.py` exercises `zygisk/module/post-fs-data.sh`, `service.sh`, `daemon`, and `emulated-soft-reboot.sh` in isolated temporary directories without touching the host device's mounts or processes:

```bash
python3 tests/softreboot/run_tests.py
```

Covers:
1. `post-fs-data.sh` `KSU` / `APATCH` gating vs Magisk no-op exit.
2. `service.sh` + `daemon` private mount-namespace gating across `unshare -m` failure, shared-root failure, BusyBox `mount --make-rslave /`, and Toybox `mount -o rslave none /` (`VECTOR_SHADOW_OK=1` vs `VECTOR_NO_SHADOW=1`).
3. `emulated-soft-reboot.sh` bare `$0` `MODDIR` resolution and `/proc/<pid>/stat` field-22 start-time parsing with spaces/parentheses in `comm`.
