# Native Logging & OEM Veneer Host Tests

`run_tests.py` compiles production `native/include/common/logging.h`, `ResolveOEMVeneer` from `native/include/core/native_api.h`, and `Logcat::FastWrite` from `daemon/src/main/jni/logcat.cpp` on the host (with ASan/UBSan when supported by the host toolchain):

```bash
python3 tests/logging/run_tests.py
```

Covers:
1. `LogToAndroid` (`fmt::format_to_n`) exact-fit (`1023` bytes), boundary (`1024` bytes), and overflow (`4096` bytes) NUL-termination at `*result.out`.
2. `Logcat::FastWrite` `snprintf` truncation clamping on oversized log tags and out-of-range priority indices.
3. `ResolveOEMVeneer` ARM64 `x16`/`x17` veneer unwrapping, multi-hop chains, self-loop guards, null pointers, and 4-byte alignment checks.
