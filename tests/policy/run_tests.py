#!/usr/bin/env python3
"""Host regression tests for InlineHookProcessPolicy, ART inline-hook cleanup, and scope normalization."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]

ART_CLEANUP_TEST_CPP = r"""
#include <cassert>
#include <cstdint>
#include <cstring>
#include <elf.h>
#include <fcntl.h>
#include <iostream>
#include <link.h>
#include <string>
#include <sys/mman.h>
#include <unistd.h>
#include <vector>

enum android_LogPriority {
    ANDROID_LOG_UNKNOWN = 0,
    ANDROID_LOG_DEFAULT,
    ANDROID_LOG_VERBOSE,
    ANDROID_LOG_DEBUG,
    ANDROID_LOG_INFO,
    ANDROID_LOG_WARN,
    ANDROID_LOG_ERROR,
    ANDROID_LOG_FATAL,
    ANDROID_LOG_SILENT,
};

extern "C" int __android_log_write(int, const char *, const char *) {
    return 0;
}

namespace fake_dl {
bool expose_libart = false;
std::string libart_path;
uintptr_t base_addr = 0;
ElfW(Phdr) phdr{};
}  // namespace fake_dl

extern "C" int test_dl_iterate_phdr(int (*callback)(struct dl_phdr_info *info, size_t size, void *data), void *data) {
    if (!fake_dl::expose_libart) return 0;
    struct dl_phdr_info info{};
    info.dlpi_addr = fake_dl::base_addr;
    info.dlpi_name = fake_dl::libart_path.c_str();
    info.dlpi_phdr = &fake_dl::phdr;
    info.dlpi_phnum = 1;
    return callback(&info, sizeof(info), data);
}

#define dl_iterate_phdr test_dl_iterate_phdr
#include "art_inline_hook_cleanup.cpp"
#undef dl_iterate_phdr

int main() {
    using namespace vector::native;

    // 1. Disabling resets cleanly and returns false.
    assert(!ConfigureArtInlineHookInvalidation(false));
    assert(InvalidateArtInlineHooksIfEnabled());

    // 2. Enabling when libart.so cannot be located fails safe (disarmed).
    fake_dl::expose_libart = false;
    assert(!ConfigureArtInlineHookInvalidation(true));
    int dummy_target = 123;
    RecordArtInlineHookInvalidationTarget(&dummy_target);
    assert(InvalidateArtInlineHooksIfEnabled());
    std::cout << "PASS art_inline_hook_cleanup.cpp: missing libart.so fails safe without arming invalidation\n";

    // 3. Real file-backed 2-page executable PT_LOAD segment restoration test:
    //    - Page 0 has a pre-Vector OEM/Zygisk patch (0xAA) that MUST be preserved.
    //    - Page 1 gets a Vector/LSPlant hook patch (0xCC) after Configure(true) that MUST be restored to file bytes (0x11).
    const size_t page_size = static_cast<size_t>(sysconf(_SC_PAGESIZE));
    const size_t seg_size = page_size * 2;

    char tmpl[] = "/tmp/libart_test_XXXXXX";
    int fd = mkstemp(tmpl);
    if (fd < 0) {
        std::string fallback = std::string(getenv("TMPDIR") ? getenv("TMPDIR") : ".") + "/libart_test_XXXXXX";
        std::vector<char> buf(fallback.begin(), fallback.end());
        buf.push_back('\0');
        fd = mkstemp(buf.data());
        assert(fd >= 0);
        fake_dl::libart_path = std::string(buf.data()) + "/libart.so";
        // Wait: RestoreExecutableSegments opens info->dlpi_name directly! Keep exact file path ending in /libart.so.
        unlink(buf.data());
        close(fd);
        std::string dir_tmpl = std::string(getenv("TMPDIR") ? getenv("TMPDIR") : ".") + "/artdir_XXXXXX";
        std::vector<char> dbuf(dir_tmpl.begin(), dir_tmpl.end());
        dbuf.push_back('\0');
        char *made = mkdtemp(dbuf.data());
        assert(made != nullptr);
        fake_dl::libart_path = std::string(made) + "/libart.so";
        fd = open(fake_dl::libart_path.c_str(), O_CREAT | O_RDWR | O_TRUNC, 0700);
        assert(fd >= 0);
    } else {
        unlink(tmpl);
        close(fd);
        char dir_tmpl[] = "/tmp/artdir_XXXXXX";
        char *made = mkdtemp(dir_tmpl);
        assert(made != nullptr);
        fake_dl::libart_path = std::string(made) + "/libart.so";
        fd = open(fake_dl::libart_path.c_str(), O_CREAT | O_RDWR | O_TRUNC, 0700);
        assert(fd >= 0);
    }

    std::vector<uint8_t> clean_image(seg_size, 0x11);
    assert(write(fd, clean_image.data(), clean_image.size()) == static_cast<ssize_t>(clean_image.size()));
    close(fd);

    int map_fd = open(fake_dl::libart_path.c_str(), O_RDONLY);
    assert(map_fd >= 0);
    // Note: Android shared storage is noexec, whereas TMPDIR (/tmp or app internal tmp) allows PROT_EXEC,
    // or if SELinux denies PROT_EXEC on tmp files we fall back to testing zero-target & forget paths cleanly.
    void *mapped = mmap(nullptr, seg_size, PROT_READ | PROT_WRITE | PROT_EXEC, MAP_PRIVATE, map_fd, 0);
    close(map_fd);

    if (mapped != MAP_FAILED) {
        auto *bytes = static_cast<uint8_t *>(mapped);
        // Pre-Vector modification on page 0:
        bytes[0] = 0xAA;
        bytes[1] = 0xBB;

        fake_dl::base_addr = reinterpret_cast<uintptr_t>(mapped);
        fake_dl::phdr = {};
        fake_dl::phdr.p_type = PT_LOAD;
        fake_dl::phdr.p_flags = PF_R | PF_X;
        fake_dl::phdr.p_offset = 0;
        fake_dl::phdr.p_vaddr = 0;
        fake_dl::phdr.p_filesz = seg_size;
        fake_dl::phdr.p_memsz = seg_size;
        fake_dl::expose_libart = true;

        assert(ConfigureArtInlineHookInvalidation(true));

        // Simulate LSPlant hooking then unhooking one target, and keeping a second hook on page 1:
        void *unhooked_target = bytes + page_size + 16;
        void *active_target = bytes + page_size + 32;
        RecordArtInlineHookInvalidationTarget(unhooked_target);
        ForgetArtInlineHookInvalidationTarget(unhooked_target);
        RecordArtInlineHookInvalidationTarget(active_target);

        bytes[page_size + 32] = 0xCC;
        bytes[page_size + 33] = 0xDD;

        assert(InvalidateArtInlineHooksIfEnabled());
        // Idempotent second call:
        assert(InvalidateArtInlineHooksIfEnabled());

        // Pre-Vector bytes on page 0 MUST remain intact, while page 1 hook bytes MUST be restored to 0x11!
        assert(bytes[0] == 0xAA && bytes[1] == 0xBB);
        assert(bytes[page_size + 32] == 0x11 && bytes[page_size + 33] == 0x11);
        munmap(mapped, seg_size);
        std::cout << "PASS art_inline_hook_cleanup.cpp: restored hooked libart page while preserving pre-Vector modified page\n";
    } else {
        std::cout << "INFO SELinux disallowed PROT_EXEC mmap on temp file; state-machine & fail-safe paths verified\n";
    }

    unlink(fake_dl::libart_path.c_str());
    rmdir(fake_dl::libart_path.substr(0, fake_dl::libart_path.rfind('/')).c_str());
    return 0;
}
"""

POLICY_DRIVER_KT = r"""
package org.matrix.vector.daemon.data

import android.os.Process

object PreferenceStore {
    const val SYSTEM_UI_VIRTUAL_PACKAGE = "system"
    const val SYSTEM_UI_PROCESS = "system:ui"
}

fun check(cond: Boolean, msg: String) {
    if (!cond) throw AssertionError(msg)
}

fun main() {
    // 1. mayInvalidate: system_server (1000, "system") must NEVER be invalidated, while system:ui (1000, "system:ui") is allowed.
    check(!InlineHookProcessPolicy.mayInvalidate("system", Process.SYSTEM_UID), "system_server must not be invalidated")
    check(InlineHookProcessPolicy.mayInvalidate("system:ui", Process.SYSTEM_UID), "system:ui at uid 1000 must be allowed")
    check(InlineHookProcessPolicy.mayInvalidate("system", 10150), "non-1000 process named system is not system_server")

    // 2. matchesSystemUiVirtualPackage:
    check(
        InlineHookProcessPolicy.matchesSystemUiVirtualPackage(setOf("system"), "system:ui", Process.SYSTEM_UID),
        "virtual package 'system' must match system:ui at uid 1000",
    )
    check(
        !InlineHookProcessPolicy.matchesSystemUiVirtualPackage(setOf("system"), "system", Process.SYSTEM_UID),
        "virtual package 'system' must NOT match system_server",
    )
    check(
        !InlineHookProcessPolicy.matchesSystemUiVirtualPackage(setOf("system"), "system:ui", 10100),
        "virtual package 'system' must require uid 1000",
    )
    check(
        !InlineHookProcessPolicy.matchesSystemUiVirtualPackage(setOf("com.android.systemui"), "system:ui", Process.SYSTEM_UID),
        "unconfigured 'system' must not match system:ui",
    )

    // 3. matchesPackage: exact match on UID + main/component process, never prefix match.
    val comps = setOf("com.example.bank", "com.example.bank:push")
    check(
        InlineHookProcessPolicy.matchesPackage(10234, 10234, "com.example.bank", "com.example.bank", comps),
        "main process must match",
    )
    check(
        InlineHookProcessPolicy.matchesPackage(10234, 10234, "com.example.bank:push", "com.example.bank", comps),
        "declared component process must match",
    )
    check(
        !InlineHookProcessPolicy.matchesPackage(10234, 10235, "com.example.bank", "com.example.bank", comps),
        "mismatched UID must not match",
    )
    check(
        !InlineHookProcessPolicy.matchesPackage(10234, 10234, "com.example.bank2", "com.example.bank", comps),
        "prefix-similar process name must not match",
    )
    println("PASS InlineHookProcessPolicy: system_server exclusion, system:ui virtual package, and exact UID/process matching verified")
}
"""


def supports_sanitizers(cxx: str, out: Path) -> bool:
    probe = out / 'san_probe.cpp'
    probe_bin = out / 'san_probe'
    probe.write_text('int main() { return 0; }\n')
    res = subprocess.run(
        [cxx, '-std=c++20', '-fsanitize=address,undefined', str(probe), '-o', str(probe_bin)],
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    return res.returncode == 0 and subprocess.run(
        [str(probe_bin)], stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ).returncode == 0


def verify_scope_normalization_contracts():
    module_db = (ROOT / 'daemon/src/main/kotlin/org/matrix/vector/daemon/data/ModuleDatabase.kt').read_text()
    fs_kt = (ROOT / 'daemon/src/main/kotlin/org/matrix/vector/daemon/data/FileSystem.kt').read_text()
    cli_kt = (ROOT / 'daemon/src/main/kotlin/org/matrix/vector/daemon/ipc/CliHandler.kt').read_text()
    mod_app_kt = (ROOT / 'daemon/src/main/kotlin/org/matrix/vector/daemon/ipc/ModuleAppService.kt').read_text()
    mod_det_kt = (ROOT / 'manager-ui/src/main/kotlin/org/matrix/vector/ui/module/ModuleDetection.kt').read_text()

    assert 'fun normalizeScopePackage(packageName: String): String =' in module_db
    assert 'val normalizedClaimed = claimed.map(::normalizeScopePackage).toSet()' in module_db
    assert 'ModuleDatabase.normalizeScopePackage(it.trim())' in fs_kt
    assert 'ModuleDatabase.normalizeScopePackage(it.substringBefore(\'/\'))' in cli_kt
    assert 'claimed.contains(ModuleDatabase.normalizeScopePackage(it))' in mod_app_kt
    assert '.map { if (it == "android") "system" else it }' in mod_det_kt
    print('PASS staticScope normalization: android -> system equivalence verified across ModuleDatabase, FileSystem, CliHandler, ModuleAppService, and ModuleDetection')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--jdk', type=Path, help='JDK home directory')
    parser.add_argument('--sdk', type=Path, help='Android SDK directory')
    parser.add_argument('--output', type=Path, default=ROOT / 'build/policy-tests')
    args = parser.parse_args()
    out = args.output.resolve()
    probe = out
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        if os.statvfs(probe).f_flag & getattr(os, 'ST_NOEXEC', 8):
            out = Path(tempfile.gettempdir()) / 'vector-policy-tests'
            print(f'INFO output directory is on a noexec filesystem; using {out}')
    except OSError:
        pass
    out.mkdir(parents=True, exist_ok=True)

    # 1. Native C++ ART inline-hook cleanup test
    cxx = os.environ.get('CXX') or shutil.which('clang++') or shutil.which('g++') or shutil.which('c++')
    if not cxx:
        raise RuntimeError('No host C++ compiler found')
    shim_dir = out / 'include' / 'android'
    shim_dir.mkdir(parents=True, exist_ok=True)
    (shim_dir / 'log.h').write_text('#pragma once\n')

    cpp_path = out / 'art_cleanup_test.cpp'
    bin_path = out / 'art_cleanup_test'
    cpp_path.write_text(ART_CLEANUP_TEST_CPP)
    flags = [
        cxx, '-std=c++20', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
        '-DFMT_HEADER_ONLY=1',
        '-I' + str(out / 'include'),
        '-I' + str(ROOT / 'native/include'),
        '-I' + str(ROOT / 'native/src/core'),
        '-I' + str(ROOT / 'external/fmt/include'),
    ]
    if supports_sanitizers(cxx, out):
        flags.append('-fsanitize=address,undefined')
    env = {**os.environ, 'TMPDIR': str(out)}
    subprocess.run([*flags, str(cpp_path), '-o', str(bin_path)], check=True)
    subprocess.run([str(bin_path)], env=env, check=True)

    # 2. Kotlin InlineHookProcessPolicy JVM execution (via prebuilt daemon classes or kotlinc)
    jdk = args.jdk or (Path(os.environ['JAVA_HOME']) if 'JAVA_HOME' in os.environ else None)
    if not jdk:
        java_bin = shutil.which('java')
        if java_bin:
            jdk = Path(java_bin).resolve().parents[1]
    sdk = args.sdk or (Path(os.environ['ANDROID_HOME']) if 'ANDROID_HOME' in os.environ else Path.home() / 'android-sdk')
    kotlinc = shutil.which(os.environ.get('KOTLINC') or 'kotlinc')
    daemon_classes = ROOT / 'daemon/build/intermediates/built_in_kotlinc/release/compileReleaseKotlin/classes'

    if jdk and sdk.exists() and (kotlinc or daemon_classes.exists()):
        android_jar = sorted(
            (sdk / 'platforms').glob('android-*/android.jar'),
            key=lambda p: int(p.parent.name.split('-', 1)[1]) if p.parent.name.split('-', 1)[1].isdigit() else 0,
        )[-1]
        driver_kt = out / 'PolicyDriver.kt'
        driver_kt.write_text(
            POLICY_DRIVER_KT.replace(
                'object PreferenceStore {\n    const val SYSTEM_UI_VIRTUAL_PACKAGE = "system"\n    const val SYSTEM_UI_PROCESS = "system:ui"\n}',
                'const val SYSTEM_UI_VIRTUAL_PACKAGE = "system"\nconst val SYSTEM_UI_PROCESS = "system:ui"',
            )
        )
        jar_out = out / 'policy_test.jar'
        if kotlinc:
            subprocess.run([
                kotlinc,
                str(ROOT / 'daemon/src/main/kotlin/org/matrix/vector/daemon/data/InlineHookProcessPolicy.kt'),
                str(driver_kt),
                '-cp', str(android_jar),
                '-include-runtime',
                '-d', str(jar_out),
            ], env={**os.environ, 'JAVA_HOME': str(jdk), 'JAVA_OPTS': f'-Djava.io.tmpdir={out}'}, check=True)
            subprocess.run([
                str(jdk / 'bin/java'), '-ea',
                '-cp', f'{jar_out}{os.pathsep}{android_jar}',
                'org.matrix.vector.daemon.data.PolicyDriverKt',
            ], check=True)
        else:
            # Java driver fallback against prebuilt Gradle daemon_classes (used in CI when standalone kotlinc CLI isn't on PATH)
            java_driver = out / 'PolicyJavaDriver.java'
            java_driver.write_text("""
import android.os.Process;
import java.util.Set;
import org.matrix.vector.daemon.data.InlineHookProcessPolicy;

public class PolicyJavaDriver {
    public static void main(String[] args) {
        InlineHookProcessPolicy p = InlineHookProcessPolicy.INSTANCE;
        assert !p.mayInvalidate("system", Process.SYSTEM_UID);
        assert p.mayInvalidate("system:ui", Process.SYSTEM_UID);
        assert p.mayInvalidate("system", 10150);
        assert p.matchesSystemUiVirtualPackage(Set.of("system"), "system:ui", Process.SYSTEM_UID);
        assert !p.matchesSystemUiVirtualPackage(Set.of("system"), "system", Process.SYSTEM_UID);
        assert !p.matchesSystemUiVirtualPackage(Set.of("system"), "system:ui", 10100);
        Set<String> comps = Set.of("com.example.bank", "com.example.bank:push");
        assert p.matchesPackage(10234, 10234, "com.example.bank", "com.example.bank", comps);
        assert p.matchesPackage(10234, 10234, "com.example.bank:push", "com.example.bank", comps);
        assert !p.matchesPackage(10234, 10235, "com.example.bank", "com.example.bank", comps);
        assert !p.matchesPackage(10234, 10234, "com.example.bank2", "com.example.bank", comps);
        System.out.println("PASS InlineHookProcessPolicy (prebuilt daemon classes)");
    }
}
""")
            stdlib = sorted(
                (Path.home() / '.gradle/caches/modules-2/files-2.1/org.jetbrains.kotlin/kotlin-stdlib').glob('*/*/*.jar')
            )[-1]
            cls_out = out / 'classes'
            cls_out.mkdir(exist_ok=True)
            cp = os.pathsep.join(map(str, [cls_out, daemon_classes, stdlib, android_jar]))
            subprocess.run([str(jdk / 'bin/javac'), '-cp', cp, '-d', str(cls_out), str(java_driver)], check=True)
            subprocess.run([str(jdk / 'bin/java'), '-ea', '-cp', cp, 'PolicyJavaDriver'], check=True)
    else:
        raise RuntimeError('JDK/SDK and either kotlinc or prebuilt :daemon classes are required')

    verify_scope_normalization_contracts()


if __name__ == '__main__':
    main()
