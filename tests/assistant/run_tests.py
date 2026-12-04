#!/usr/bin/env python3
"""Host regression tests for the Zygisk-Assistant port (mountinfo parsing and unmount policy)."""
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
#include "assistant.h"
using namespace vector::assistant;

static MountEntry parse(const char *l) {
    MountEntry e;
    assert(ParseMountInfoLine(l, e));
    return e;
}

int main() {
    auto m = parse("36 35 98:0 /data/adb/modules /system/bin rw,noatime shared:1 - ext4 /dev/block/dm-9 rw");
    assert(m.root == "/data/adb/modules" && m.mount_point == "/system/bin" && m.fs_type == "ext4");
    assert(ShouldUnmount(m));  // root under /data/adb
    m = parse("40 35 0:50 / /data/adb/modules rw - tmpfs tmpfs rw");
    assert(ShouldUnmount(m));  // mount point under /data/adb
    m = parse("41 35 0:51 / /system/etc rw - overlay KSU rw,lowerdir=/x");
    assert(ShouldUnmount(m));  // KSU overlay
    m = parse("42 35 0:52 / /vendor rw - overlay magisk rw");
    assert(ShouldUnmount(m));
    m = parse("43 35 0:53 / /mnt/x rw - tmpfs worker rw");
    assert(ShouldUnmount(m));
    m = parse("44 35 0:54 / /system ro - overlay overlay ro");
    assert(!ShouldUnmount(m));  // stock overlay is kept
    m = parse("45 35 0:55 / /data rw - f2fs /dev/block/dm-9 rw");
    assert(!ShouldUnmount(m));
    m = parse("46 35 0:56 / /sdcard/My\\040Dir rw - sdcardfs /data/media rw");
    assert(m.mount_point == "/sdcard/My Dir" && !ShouldUnmount(m));  // octal unescape
    MountEntry bad;
    assert(!ParseMountInfoLine("garbage line", bad));
    std::puts("PASS assistant: mountinfo parsing and unmount policy verified");
    return 0;
}
'''


def main() -> int:
    tmp_root = os.environ.get('TMPDIR') or tempfile.gettempdir()
    cxx = shutil.which('clang++') or shutil.which('g++') or shutil.which('c++')
    if not cxx:
        print('SKIP assistant: no C++ compiler')
        return 0
    with tempfile.TemporaryDirectory(dir=tmp_root) as d:
        t = Path(d)
        (t / 'test.cpp').write_text(TEST_CPP)
        exe = t / 'assistant_test'
        r = subprocess.run([cxx, '-std=c++23', '-DVECTOR_ASSISTANT_HOST_TEST', f'-I{SRC}',
                            str(t / 'test.cpp'), str(SRC / 'assistant.cpp'), '-o', str(exe)],
                           capture_output=True, text=True)
        if r.returncode:
            print(r.stdout + r.stderr)
            return 1
        r = subprocess.run([str(exe)], capture_output=True, text=True)
        print(r.stdout + r.stderr, end='')
        return r.returncode


if __name__ == '__main__':
    sys.exit(main())
