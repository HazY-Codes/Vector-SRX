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

    // Android 11+ /data_mirror secondary root="/" mount on the same device 254:40 AFTER /data
    std::vector<MountEntry> mirror_table = {
        parse("10 1 254:0 / / ro - ext4 /dev/block/dm-0 ro"),
        parse("20 10 254:40 / /data rw - f2fs /dev/block/dm-40 rw"),
        parse("25 10 254:40 / /data_mirror/data_ce/null/0 rw - f2fs /dev/block/dm-40 rw"),
        parse("30 10 254:40 /adb/modules/foo/system/bin/su /system/bin/su ro - f2fs /dev/block/dm-40 rw"),
        parse("31 10 254:40 /local/tmp/file /system/etc/hosts ro - f2fs /dev/block/dm-40 rw"),
    };
    const auto mirror_roots = BuildDeviceRootMap(mirror_table);
    const auto resolved_su = ResolveTrueRoots(mirror_table[3], mirror_roots);
    assert(resolved_su.size() == 2);
    assert(resolved_su[0] == "/data/adb/modules/foo/system/bin/su");
    assert(resolved_su[1] == "/data_mirror/data_ce/null/0/adb/modules/foo/system/bin/su");
    assert(ResolveTrueRoot(mirror_table[3], mirror_roots) == "/data/adb/modules/foo/system/bin/su");
    assert(ShouldUnmount(mirror_table[3], resolved_su));
    assert(!ShouldUnmount(mirror_table[4], ResolveTrueRoots(mirror_table[4], mirror_roots)));

    // Even if /data_mirror appears before /data in mountinfo, ShouldUnmount still matches /data/adb
    std::vector<MountEntry> reversed_mirror_table = {
        parse("25 10 254:40 / /data_mirror/data_ce/null/0 rw - f2fs /dev/block/dm-40 rw"),
        parse("20 10 254:40 / /data rw - f2fs /dev/block/dm-40 rw"),
        parse("30 10 254:40 /adb/modules/foo/system/bin/su /system/bin/su ro - f2fs /dev/block/dm-40 rw"),
    };
    const auto rev_roots = BuildDeviceRootMap(reversed_mirror_table);
    assert(ShouldUnmount(reversed_mirror_table[2],
                         ResolveTrueRoots(reversed_mirror_table[2], rev_roots)));

    // Linux 6.8+ (Android 15-17) lowerdir+ and datadir+ overlay options
    m = parse("47 35 0:57 / /system/bin ro - overlay overlay ro,lowerdir+=/data/adb/modules/x");
    assert(ShouldUnmount(m));
    m = parse("48 35 0:58 / /system/etc ro - overlay overlay ro,lowerdir+=/system/etc:/debug_ramdisk/overlay");
    assert(ShouldUnmount(m));
    m = parse("49 35 0:59 / /vendor/etc ro - overlay overlay ro,datadir+=/data/adb/data");
    assert(ShouldUnmount(m));
    m = parse("50 35 0:60 / /product/etc ro - overlay overlay ro,datadir+=/product/base:/data/adb/data");
    assert(ShouldUnmount(m));
    m = parse("51 35 0:61 / /system/lib64 ro - overlay overlay ro,lowerdir+=/system/lib64,datadir+=/data/adb_other/data");
    assert(!ShouldUnmount(m));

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


def supports_sanitizers(cxx: str, out: Path) -> bool:
    probe = out / 'san_probe.cpp'
    probe_bin = out / 'san_probe'
    probe.write_text('int main() { return 0; }\n')
    res = subprocess.run(
        [cxx, '-std=c++23', '-fsanitize=address,undefined', str(probe), '-o', str(probe_bin)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if res.returncode != 0:
        return False
    run_res = subprocess.run([str(probe_bin)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return run_res.returncode == 0


def main() -> int:
    tmp_root = os.environ.get('TMPDIR') or tempfile.gettempdir()
    cxx = os.environ.get('CXX') or shutil.which('clang++') or shutil.which('g++') or shutil.which('c++')
    if not cxx:
        print('SKIP assistant: no C++ compiler')
        return 0
    with tempfile.TemporaryDirectory(dir=tmp_root) as d:
        t = Path(d)
        (t / 'test.cpp').write_text(TEST_CPP)
        exe = t / 'assistant_test'
        flags = [
            cxx,
            '-std=c++23',
            '-Wall',
            '-Wextra',
            '-DVECTOR_ASSISTANT_HOST_TEST',
            f'-I{SRC}',
        ]
        if supports_sanitizers(cxx, t):
            flags.append('-fsanitize=address,undefined')
            print('INFO assistant: sanitizers enabled (-fsanitize=address,undefined)')
        r = subprocess.run(
            [*flags, str(t / 'test.cpp'), str(SRC / 'assistant.cpp'), '-o', str(exe)],
            capture_output=True,
            text=True,
        )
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
