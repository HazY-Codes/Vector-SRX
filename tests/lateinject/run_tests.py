#!/usr/bin/env python3
"""Host regression tests for the late-injection fix in Main.forkCommon and the
soft-reboot callback re-notification in HandleSystemServerProcessHooker.initSystemServer.

Compiles the production Kotlin sources (Main.kt, SystemServerHookers.kt) against
host stubs for Android/Xposed dependencies, then runs test mains that assert the
fixed behavior. These tests run under verify_local.py CI so neither fix can
regress silently.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
STUBS_DIR = ROOT / "tests/lateinject/stubs"

XPOSED_HOOKERS = (
    ROOT / "xposed/src/main/kotlin/org/matrix/vector/impl/hookers/SystemServerHookers.kt"
)
ZYGISK_MAIN = ROOT / "zygisk/src/main/kotlin/org/matrix/vector/core/Main.kt"

HOOKERS_TEST = ROOT / "tests/lateinject/TestSystemServerHookers.kt"
MAIN_TEST = ROOT / "tests/lateinject/TestMainLateInject.kt"

# All stub .kt files, one package per file.
STUB_FILES = sorted(STUBS_DIR.rglob("*.kt"))


def run_step(name: str, cmd: list[str]) -> bool:
    print(f"\n==> [{name}]")
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.stdout:
        print(proc.stdout, end="")
    if proc.stderr:
        print(proc.stderr, end="")
    if proc.returncode != 0:
        print(f"FAIL [{name}] (exit {proc.returncode})")
        return False
    print(f"PASS [{name}]")
    return True


def kotlin_available() -> bool:
    return bool(shutil.which("kotlinc") and shutil.which("kotlin"))


def main() -> int:
    if not kotlin_available():
        print("SKIP lateinject: kotlinc/kotlin not found")
        return 0

    tmp_root = os.environ.get("TMPDIR") or tempfile.gettempdir()
    kotlinc = shutil.which("kotlinc")
    kotlin = shutil.which("kotlin")

    results = []

    # ------------------------------------------------------------------
    # Test 1: SystemServerHookers soft-reboot callback re-notification
    # ------------------------------------------------------------------
    with tempfile.TemporaryDirectory(dir=tmp_root) as d:
        out = Path(d)
        cmd = [
            kotlinc,
            *[str(f) for f in STUB_FILES],
            str(XPOSED_HOOKERS),
            str(HOOKERS_TEST),
            "-d",
            str(out),
        ]
        if not run_step("Compile: SystemServerHookers + soft-reboot test", cmd):
            results.append(False)
        else:
            run_cmd = [kotlin, "-cp", str(out), "org.matrix.vector.impl.hookers.TestSystemServerHookersKt"]
            results.append(run_step("Run: SystemServerHookers soft-reboot test", run_cmd))

    # ------------------------------------------------------------------
    # Test 2: Main.forkCommon late-inject hook-init path
    # ------------------------------------------------------------------
    with tempfile.TemporaryDirectory(dir=tmp_root) as d:
        out = Path(d)
        cmd = [
            kotlinc,
            *[str(f) for f in STUB_FILES],
            str(XPOSED_HOOKERS),
            str(ZYGISK_MAIN),
            str(MAIN_TEST),
            "-d",
            str(out),
        ]
        if not run_step("Compile: Main.kt + late-inject test", cmd):
            results.append(False)
        else:
            run_cmd = [kotlin, "-cp", str(out), "org.matrix.vector.core.TestMainLateInjectKt"]
            results.append(run_step("Run: Main.kt late-inject test", run_cmd))

    passed = sum(1 for r in results if r)
    total = len(results)
    print(f"\n=== Late-inject host tests: {passed}/{total} passed ===")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
