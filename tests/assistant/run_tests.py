#!/usr/bin/env python3
"""Host regression tests for the Zygisk-Assistant port (mountinfo parsing, root resolution, and unmount policy)."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / 'zygisk/src/main/cpp'

TEST_CPP = r'''
#include <cassert>
#include <cstdio>
#include <vector>
#include "assistant.h"
using namespace vector::assistant;

static MountEntry parse(const char *l) {
    MountEntry e;
    assert(ParseMountInfoLine(l, e));
    return e;
}

int main() {
    auto m = parse("36 35 98:0 /data/adb/modules /system/bin rw,noatime shared:1 - ext4 /dev/block/dm-9 rw");
    assert(m.device == "98:0" && m.root == "/data/adb/modules" && m.mount_point == "/system/bin" &&
           m.fs_type == "ext4" && m.super_options == "rw");
    assert(ShouldUnmount(m));  // direct root under /data/adb

    m = parse("40 35 0:50 / /data/adb/modules rw - tmpfs tmpfs rw");
    assert(ShouldUnmount(m));  // mount point under /data/adb

    m = parse("41 35 0:51 / /system/etc rw - overlay KSU rw,lowerdir=/x");
    assert(ShouldUnmount(m));  // KSU overlay

    m = parse("42 35 0:52 / /vendor rw - overlay magisk rw");
    assert(ShouldUnmount(m));

    m = parse("43 35 0:53 / /mnt/x rw - tmpfs worker rw");
    assert(ShouldUnmount(m));

    m = parse("44 35 0:54 / /system ro - overlay overlay ro,lowerdir=/system:/vendor");
    assert(!ShouldUnmount(m));  // stock overlay is kept

    // Overlay with non-KSU source (e.g. UniMount) referencing /data/adb in lowerdir/upperdir/workdir
    m = parse("44 35 0:54 / /system/app ro - overlay overlay ro,lowerdir=/system/app:/data/adb/modules/foo/system/app");
    assert(ShouldUnmount(m));
    m = parse("44 35 0:54 / /system/etc rw - overlay unimount rw,upperdir=/data/adb/upper,workdir=/data/adb/work");
    assert(ShouldUnmount(m));
    m = parse("44 35 0:54 / /system/etc rw - overlay overlay rw,workdir=/debug_ramdisk/work");
    assert(ShouldUnmount(m));

    // Path boundary safety: /data/adb_other must NOT match /data/adb
    m = parse("45 35 0:55 / /data/adb_other rw - f2fs /dev/block/dm-9 rw");
    assert(!ShouldUnmount(m));
    m = parse("45 35 0:55 / /system ro - overlay overlay ro,lowerdir=/data/adb_other/foo");
    assert(!ShouldUnmount(m));

    // Device-relative root resolution: /data on 254:40, bind mount root=/adb/modules/foo
    std::vector<MountEntry> table = {
        parse("10 1 254:0 / / ro - ext4 /dev/block/dm-0 ro"),
        parse("20 10 254:40 / /data rw - f2fs /dev/block/dm-40 rw"),
        parse("30 10 254:40 /adb/modules/foo/system/bin/su /system/bin/su ro - f2fs /dev/block/dm-40 rw"),
        parse("31 10 254:40 /local/tmp/file /system/etc/hosts ro - f2fs /dev/block/dm-40 rw"),
    };
    const auto dev_roots = BuildDeviceRootMap(table);
    assert(ResolveTrueRoot(table[2], dev_roots) == "/data/adb/modules/foo/system/bin/su");
    assert(ShouldUnmount(table[2], ResolveTrueRoot(table[2], dev_roots)));
    assert(ResolveTrueRoot(table[3], dev_roots) == "/data/local/tmp/file");
    assert(!ShouldUnmount(table[3], ResolveTrueRoot(table[3], dev_roots)));

    // Octal unescape
    m = parse("46 35 0:56 / /sdcard/My\\040Dir rw - sdcardfs /data/media rw");
    assert(m.mount_point == "/sdcard/My Dir" && !ShouldUnmount(m));

    // Malformed lines
    MountEntry bad;
    assert(!ParseMountInfoLine("garbage line", bad));
    assert(!ParseMountInfoLine("1 2 3:4 / / rw - ext4 /dev/x", bad));  // missing super_opts

    std::puts("PASS assistant: mountinfo parsing, device root resolution, and unmount policy verified");
    return 0;
}
'''


def main() -> int:
    tmp_root = os.environ.get('TMPDIR') or tempfile.gettempdir()
    cxx = shutil.which('clang++') or shutil.which('g++') or shutil.which('c++')
    if not cxx:
        print('SKIP assistant: no C++ compiler')
        return 0
    # Android-targeting clang++ needs explicit include paths: libc++ headers
    # under $PREFIX/include/c++/v1 and system C headers under $PREFIX/include.
    # Copy real system headers to a temp dir and add arch stubs so the test is
    # self-contained without needing an NDK sysroot.
    extra_flags = []
    prefix = os.environ.get('PREFIX', '')
    for inc in (os.path.join(prefix, 'include', 'c++', 'v1'),
                os.path.join(prefix, 'include')):
        if os.path.isdir(inc):
            extra_flags.append(f'-I{inc}')
    with tempfile.TemporaryDirectory(dir=tmp_root) as d:
        t = Path(d)
        # Copy real system headers, then overlay arch stubs for what's missing.
        stub_dir = t / 'stub_include'
        stub_dir.mkdir(exist_ok=True)
        src_inc = os.path.join(prefix, 'include')
        if os.path.isdir(src_inc):
            shutil.copytree(src_inc, stub_dir / 'system',
                            dirs_exist_ok=True,
                            ignore_dangling_symlinks=True)
        # Arch-specific stubs (normally from NDK sysroot)
        (stub_dir / 'asm').mkdir(exist_ok=True)
        (stub_dir / 'asm' / 'types.h').write_text(
            "#ifndef _ASM_TYPES_H\n"
            "#define _ASM_TYPES_H\n"
            "#include <asm/posix_types.h>\n"
            "#endif\n"
        )
        (stub_dir / 'asm' / 'posix_types.h').write_text(
            "#ifndef _ASM_POSIX_TYPES_H\n"
            "#define _ASM_POSIX_TYPES_H\n"
            "typedef unsigned char __uint8_t;\n"
            "typedef unsigned short __uint16_t;\n"
            "typedef unsigned int __uint32_t;\n"
            "typedef unsigned long __uint64_t;\n"
            "typedef signed char __int8_t;\n"
            "typedef signed short __int16_t;\n"
            "typedef signed int __int32_t;\n"
            "typedef signed long __int64_t;\n"
            "typedef __uint8_t u_int8_t;\n"
            "typedef __uint16_t u_int16_t;\n"
            "typedef __uint32_t u_int32_t;\n"
            "typedef __uint64_t u_int64_t;\n"
            "typedef __int8_t int8_t;\n"
            "typedef __int16_t int16_t;\n"
            "typedef __int32_t int32_t;\n"
            "typedef __int64_t int64_t;\n"
            "typedef __uint8_t uint8_t;\n"
            "typedef __uint16_t uint16_t;\n"
            "typedef __uint32_t uint32_t;\n"
            "typedef __uint64_t uint64_t;\n"
            "typedef __uint16_t __u16;\n"
            "typedef __uint32_t __u32;\n"
            "typedef __uint64_t __u64;\n"
            "typedef unsigned int __kernel_uid32_t;\n"
            "typedef unsigned int __kernel_gid32_t;\n"
            "typedef unsigned long __kernel_uid_t;\n"
            "typedef unsigned long __kernel_gid_t;\n"
            "typedef int __kernel_pid_t;\n"
            "typedef char *__kernel_caddr_t;\n"
            "typedef long __kernel_clock_t;\n"
            "typedef int __kernel_clockid_t;\n"
            "typedef long __kernel_daddr_t;\n"
            "typedef unsigned int __kernel_mode_t;\n"
            "typedef long long __kernel_off_t;\n"
            "typedef unsigned long __kernel_ino_t;\n"
            "typedef long long __kernel_time_t;\n"
            "typedef void (*__kernel_sighandler_t)(int);\n"
            "typedef unsigned long __kernel_size_t;\n"
            "typedef long __kernel_ssize_t;\n"
            "typedef long __kernel_suseconds_t;\n"
            "typedef void *__kernel_swptr_t;\n"
            "typedef unsigned short __kernel_wchar_t;\n"
            "#endif\n"
        )
        (stub_dir / 'asm' / 'fcntl.h').write_text(
            "#ifndef _ASM_FCNTL_H\n"
            "#define _ASM_FCNTL_H\n"
            "#define O_RDONLY 00\n"
            "#define O_WRONLY 01\n"
            "#define O_RDWR 02\n"
            "#define O_CREAT 0100\n"
            "#define O_EXCL 0200\n"
            "#define O_NOCTTY 0400\n"
            "#define O_TRUNC 01000\n"
            "#define O_APPEND 02000\n"
            "#define O_NONBLOCK 04000\n"
            "#define O_SYNC 010000\n"
            "#define O_DSYNC 020000\n"
            "#define O_RSYNC 040000\n"
            "#define O_LARGEFILE 0100000\n"
            "#endif\n"
        )
        # asm/sigcontext.h used by signal.h
        (stub_dir / 'asm' / 'sigcontext.h').write_text(
            "#ifndef _ASM_SIGCONTEXT_H\n"
            "#define _ASM_SIGCONTEXT_H\n"
            "typedef struct sigcontext {\n"
            "    unsigned long fault_address;\n"
            "} sigcontext_t;\n"
            "#endif\n"
        )
        # asm/errno.h used by errno.h
        (stub_dir / 'asm' / 'errno.h').write_text(
            "#ifndef _ASM_ERRNO_H\n"
            "#define _ASM_ERRNO_H\n"
            "#define EPERM 1\n"
            "#define ENOENT 2\n"
            "#define ESRCH 3\n"
            "#define EINTR 4\n"
            "#define EIO 5\n"
            "#define ENXIO 6\n"
            "#define E2BIG 7\n"
            "#define ENOEXEC 8\n"
            "#define EBADF 9\n"
            "#define ECHILD 10\n"
            "#define EAGAIN 11\n"
            "#endif\n"
        )
        # Stub signal.h to avoid asm/signal.h dependency chain
        (stub_dir / 'signal.h').write_text(
            "#ifndef _STUB_SIGNAL_H\n"
            "#define _STUB_SIGNAL_H\n"
            "#define SIGINT 2\n"
            "#define SIGTERM 15\n"
            "#define SIGKILL 9\n"
            "typedef void (*sighandler_t)(int);\n"
            "sighandler_t signal(int, sighandler_t);\n"
            "int raise(int);\n"
            "#endif\n"
        )
        # Put arch stubs first so they override system headers where needed
        extra_flags.insert(0, f'-I{stub_dir / "asm"}')
        extra_flags.insert(0, f'-I{stub_dir / "system"}')
        extra_flags.insert(0, f'-I{stub_dir}')
        (t / 'test.cpp').write_text(TEST_CPP)
        exe = t / 'assistant_test'
        r = subprocess.run([cxx, '-std=c++23', '-Wall', '-Wextra', '-DVECTOR_ASSISTANT_HOST_TEST', f'-I{SRC}',
                            *extra_flags,
                            str(t / 'test.cpp'), str(SRC / 'assistant.cpp'), '-o', str(exe)],
                           capture_output=True, text=True)
        if r.returncode:
            print(r.stdout + r.stderr)
            return 1
        if r.stderr:
            print(r.stderr, end='')
        r = subprocess.run([str(exe)], capture_output=True, text=True)
        print(r.stdout + r.stderr, end='')
        return r.returncode


if __name__ == '__main__':
    sys.exit(main())
