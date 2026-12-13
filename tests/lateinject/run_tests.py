#!/usr/bin/env python3
"""Host regression tests for Wave 2 late-injection, Startup.java bootstrap ordering,
VectorStartup ClassLoader resolution, SystemServerHookers re-notification, and
ParasiticManagerSystemHooker idempotency.

Compiles the REAL production sources (Main.kt, Startup.java, VectorStartup.kt,
SystemServerHookers.kt, ParasiticManagerSystemHooker.kt) against lightweight host
stubs using kotlinc + javac, plus an isolated com.android.server.* class fixture,
then executes TestSystemServerHookersKt and TestMainLateInjectKt.
"""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
STUBS_DIR = ROOT / "tests/lateinject/stubs"
SERVER_DIR = ROOT / "tests/lateinject/server"

PROD_KT_FILES = [
    ROOT / "xposed/src/main/kotlin/org/matrix/vector/impl/hookers/SystemServerHookers.kt",
    ROOT / "xposed/src/main/kotlin/org/matrix/vector/impl/core/VectorStartup.kt",
    ROOT / "zygisk/src/main/kotlin/org/matrix/vector/ParasiticManagerSystemHooker.kt",
    ROOT / "zygisk/src/main/kotlin/org/matrix/vector/core/Main.kt",
]
PROD_JAVA_FILES = [
    ROOT / "legacy/src/main/java/org/matrix/vector/Startup.java",
]

STUB_FILES = [
    STUBS_DIR / "android/R.kt",
    STUBS_DIR / "android/annotation/SuppressLint.kt",
    STUBS_DIR / "android/app/AppStubs.kt",
    STUBS_DIR / "android/content/Intent.kt",
    STUBS_DIR / "android/content/pm/ActivityInfo.kt",
    STUBS_DIR / "android/os/PlatformStubs.kt",
    STUBS_DIR / "com/android/internal/os/ZygoteInit.kt",
    STUBS_DIR / "dalvik/system/DexFile.kt",
    STUBS_DIR / "de/robv/android/xposed/XposedStubs.kt",
    STUBS_DIR / "io/github/libxposed/api/XposedInterface.kt",
    STUBS_DIR / "org/matrix/vector/BuildConfig.kt",
    STUBS_DIR / "org/matrix/vector/GrapheneDclHooker.kt",
    STUBS_DIR / "org/matrix/vector/ParasiticManagerHooker.kt",
    STUBS_DIR / "org/matrix/vector/impl/VectorLifecycleManager.kt",
    STUBS_DIR / "org/matrix/vector/impl/core/VectorDeopter.kt",
    STUBS_DIR / "org/matrix/vector/impl/core/VectorServiceClient.kt",
    STUBS_DIR / "org/matrix/vector/impl/di/VectorBootstrap.kt",
    STUBS_DIR / "org/matrix/vector/impl/hookers/OtherHookers.kt",
    STUBS_DIR / "org/matrix/vector/impl/hooks/VectorHookBuilder.kt",
    STUBS_DIR / "org/matrix/vector/ipc/IFrameworkService.kt",
    STUBS_DIR / "org/matrix/vector/legacy/LegacyDelegateImpl.kt",
    STUBS_DIR / "org/matrix/vector/service/BridgeService.kt",
    STUBS_DIR / "org/matrix/vector/util/UtilStubs.kt",
]

SERVER_FILES = sorted(SERVER_DIR.rglob("*.kt"))
HOOKERS_TEST = ROOT / "tests/lateinject/TestSystemServerHookers.kt"
MAIN_TEST = ROOT / "tests/lateinject/TestMainLateInject.kt"


def find_javac() -> str | None:
    javac = shutil.which("javac")
    if javac:
        return javac
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        candidate = Path(java_home) / "bin/javac"
        if candidate.is_file():
            return str(candidate)
    return None


def find_kotlin_stdlib(kotlinc: str) -> str | None:
    candidates = []
    kotlin_home = os.environ.get("KOTLIN_HOME")
    if kotlin_home:
        candidates.append(Path(kotlin_home) / "lib/kotlin-stdlib.jar")
    resolved_home = Path(kotlinc).resolve().parent.parent
    candidates.extend([
        resolved_home / "lib/kotlin-stdlib.jar",
        resolved_home / "libexec/lib/kotlin-stdlib.jar",
        resolved_home / "share/kotlin/lib/kotlin-stdlib.jar",
        resolved_home / "opt/kotlin/lib/kotlin-stdlib.jar",
    ])
    for candidate in candidates:
        if candidate.is_file():
            return str(candidate)
    return None


def run_step(name: str, cmd: list[str], env: dict[str, str]) -> bool:
    print(f"\n==> [{name}]")
    proc = subprocess.run(cmd, capture_output=True, text=True, env=env)
    if proc.stdout:
        print(proc.stdout, end="")
    if proc.stderr:
        print(proc.stderr, end="")
    if proc.returncode != 0:
        print(f"FAIL [{name}] (exit {proc.returncode})")
        return False
    print(f"PASS [{name}]")
    return True


def main() -> int:
    kotlinc = shutil.which(os.environ.get("KOTLINC") or "kotlinc")
    kotlin = shutil.which(os.environ.get("KOTLIN") or "kotlin")
    javac = find_javac()
    if not (kotlinc and kotlin and javac):
        print("SKIP lateinject: kotlinc/kotlin/javac not found")
        return 0

    tmp_root = os.environ.get("TMPDIR") or tempfile.gettempdir()
    env = {**os.environ, "JAVA_OPTS": f"-Djava.io.tmpdir={tmp_root}"}
    stdlib_jar = find_kotlin_stdlib(kotlinc)

    with tempfile.TemporaryDirectory(dir=tmp_root) as d:
        work = Path(d)
        out = work / "main_classes"
        server_out = work / "server_classes"
        out.mkdir(parents=True, exist_ok=True)
        server_out.mkdir(parents=True, exist_ok=True)

        # 1. Compile Kotlin production sources + stubs + tests alongside Startup.java
        kotlinc_cmd = [
            kotlinc,
            *[str(f) for f in STUB_FILES],
            *[str(f) for f in PROD_KT_FILES],
            *[str(f) for f in PROD_JAVA_FILES],
            str(HOOKERS_TEST),
            str(MAIN_TEST),
            "-d",
            str(out),
        ]
        if not run_step("Compile Kotlin: Main, VectorStartup, SystemServerHookers, ParasiticManagerSystemHooker + tests", kotlinc_cmd, env):
            return 1

        # 2. Compile Startup.java against compiled Kotlin classes
        javac_cp = f"{out}{os.pathsep}{stdlib_jar}" if stdlib_jar else str(out)
        javac_cmd = [
            javac,
            "-cp",
            javac_cp,
            "-d",
            str(out),
            *[str(f) for f in PROD_JAVA_FILES],
        ]
        if not run_step("Compile Java: Startup.java", javac_cmd, env):
            return 1

        # 3. Compile isolated com.android.server.* classes into a separate directory
        server_cmd = [
            kotlinc,
            "-cp",
            str(out),
            *[str(f) for f in SERVER_FILES],
            "-d",
            str(server_out),
        ]
        if not run_step("Compile Server Fixtures: com.android.server.*", server_cmd, env):
            return 1

        results = [
            run_step(
                "Run: TestSystemServerHookers (re-notification, idempotency, retry, concurrency)",
                [kotlin, "-cp", str(out), "org.matrix.vector.impl.hookers.TestSystemServerHookersKt", str(server_out)],
                env,
            ),
            run_step(
                "Run: TestMainLateInject (Main.forkCommon, Startup.java, VectorStartup ClassLoader resolution)",
                [kotlin, "-cp", str(out), "org.matrix.vector.core.TestMainLateInjectKt", str(server_out)],
                env,
            ),
        ]

    passed = sum(1 for r in results if r)
    total = len(results)
    print(f"\n=== Late-inject host tests: {passed}/{total} passed ===")
    return 0 if all(results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
