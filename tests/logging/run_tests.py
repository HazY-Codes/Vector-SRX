#!/usr/bin/env python3
"""Host regression tests for native logging bounds, logcat snprintf clamping, and OEM veneer resolution."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]

HARNESS_CPP = r"""
#include <cassert>
#include <cstdint>
#include <cstring>
#include <fcntl.h>
#include <iostream>
#include <string>
#include <sys/uio.h>
#include <time.h>
#include <unistd.h>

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

namespace capture {
int last_prio = -1;
std::string last_tag;
std::string last_msg;
int calls = 0;

void reset() {
    last_prio = -1;
    last_tag.clear();
    last_msg.clear();
    calls = 0;
}
}  // namespace capture

extern "C" int __android_log_write(int prio, const char *tag, const char *msg) {
    capture::last_prio = prio;
    capture::last_tag = tag ? tag : "";
    // Verify NUL termination by scanning bounded length.
    size_t len = strnlen(msg, 4096);
    assert(len <= 1023);
    assert(msg[len] == '\0');
    capture::last_msg.assign(msg, len);
    ++capture::calls;
    return static_cast<int>(len);
}

#include "common/logging.h"

namespace veneer_test {
// Extract ResolveOEMVeneer directly from production header block.
// PRODUCTION_VENEER
}  // namespace veneer_test

struct AndroidLogEntry {
    long tv_sec;
    long tv_nsec;
    int32_t priority;
    int32_t uid;
    int32_t pid;
    int32_t tid;
    const char *tag;
    size_t tagLen;
    const char *message;
    size_t messageLen;
};

constexpr size_t kMaxLogSize = 4 * 1024 * 1024;
constexpr std::array<char, ANDROID_LOG_SILENT + 1> kLogChar = {
    '?', '?', 'V', 'D', 'I', 'W', 'E', 'F', 'S',
};

struct Logcat {
    static size_t FastWrite(const AndroidLogEntry& entry, int fd);
};

// PRODUCTION_FASTWRITE

int main() {
    // 1. Test native/include/common/logging.h truncation bounds (0, 1022, 1023, 1024, 4096).
    for (size_t target_len : {size_t(0), size_t(17), size_t(1022), size_t(1023), size_t(1024), size_t(4096)}) {
        capture::reset();
        std::string payload(target_len, 'X');
        vector::native::detail::LogToAndroid(ANDROID_LOG_INFO, "VectorTest", "{}", payload);
        assert(capture::calls == 1);
        assert(capture::last_tag == "VectorTest");
        size_t expected = target_len > 1023 ? 1023 : target_len;
        assert(capture::last_msg.size() == expected);
        assert(capture::last_msg == payload.substr(0, expected));
    }
    std::cout << "PASS logging.h: exact-fit and truncated format_to_n logs stay NUL-terminated within 1024-byte buffer\n";

    // 2. Test daemon/src/main/jni/logcat.cpp FastWrite snprintf clamping & priority bounds.
    int pipefd[2];
    assert(pipe(pipefd) == 0);
    std::string huge_tag(240, 'T');
    std::string body = "hello-logcat";
    AndroidLogEntry entry{
        .tv_sec = 1700000000,
        .tv_nsec = 123000000,
        .priority = 999,  // out-of-range priority should map safely to '?'
        .uid = 1000,
        .pid = 4242,
        .tid = 4243,
        .tag = huge_tag.data(),
        .tagLen = huge_tag.size(),
        .message = body.data(),
        .messageLen = body.size(),
    };
    size_t written = Logcat::FastWrite(entry, pipefd[1]);
    close(pipefd[1]);
    char read_buf[512]{};
    ssize_t got = read(pipefd[0], read_buf, sizeof(read_buf) - 1);
    close(pipefd[0]);
    assert(got > 0 && static_cast<size_t>(got) == written);
    std::string line(read_buf, static_cast<size_t>(got));
    // meta_buf is 96 bytes (max 95 written), time_buf is 19 bytes, "[ " is 2, message is 12, "\n" is 1 -> <= 129 bytes!
    assert(line.size() <= 2 + 19 + 95 + body.size() + 1);
    assert(line.find("?/") != std::string::npos);
    assert(line.rfind("hello-logcat\n") == line.size() - body.size() - 1);
    std::cout << "PASS logcat.cpp: FastWrite clamps truncated metadata snprintf length and guards priority index\n";

    // 3. Test ResolveOEMVeneer alignment, null, self-loop, and x16/x17 unwrapping.
    assert(veneer_test::ResolveOEMVeneer(nullptr) == nullptr);
    alignas(8) uint32_t real_fn[4] = {0xd503201f, 0xd65f03c0, 0, 0};  // nop; ret
    void *misaligned = reinterpret_cast<char *>(real_fn) + 1;
    assert(veneer_test::ResolveOEMVeneer(misaligned) == misaligned);

#if defined(__aarch64__)
    struct alignas(8) VeneerStub {
        uint32_t ldr;
        uint32_t br;
        void *dest;
    };
    VeneerStub hop2{0x58000050U, 0xd61f0200U, real_fn};  // x16 -> real_fn
    VeneerStub hop1{0x58000051U, 0xd61f0220U, &hop2};    // x17 -> hop2 -> real_fn
    assert(veneer_test::ResolveOEMVeneer(&hop1) == static_cast<void *>(real_fn));

    VeneerStub self_loop{0x58000051U, 0xd61f0220U, nullptr};
    self_loop.dest = &self_loop;
    assert(veneer_test::ResolveOEMVeneer(&self_loop) == static_cast<void *>(&self_loop));

    VeneerStub null_dest{0x58000050U, 0xd61f0200U, nullptr};
    assert(veneer_test::ResolveOEMVeneer(&null_dest) == static_cast<void *>(&null_dest));
    std::cout << "PASS native_api.h: ResolveOEMVeneer unwraps x17/x16 veneers and rejects null/self/misaligned targets\n";
#else
    assert(veneer_test::ResolveOEMVeneer(real_fn) == static_cast<void *>(real_fn));
    std::cout << "PASS native_api.h: non-ARM64 ResolveOEMVeneer pass-through verified\n";
#endif
    return 0;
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
    if res.returncode != 0:
        return False
    run_res = subprocess.run([str(probe_bin)], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    return run_res.returncode == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=ROOT / 'build/logging-tests')
    args = parser.parse_args()
    out = args.output.resolve()
    probe = out
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        if os.statvfs(probe).f_flag & getattr(os, 'ST_NOEXEC', 8):
            out = Path(tempfile.gettempdir()) / 'vector-logging-tests'
            print(f'INFO output directory is on a noexec filesystem; using {out}')
    except OSError:
        pass
    out.mkdir(parents=True, exist_ok=True)

    cxx = os.environ.get('CXX') or shutil.which('clang++') or shutil.which('g++') or shutil.which('c++')
    if not cxx:
        raise RuntimeError('No host C++ compiler found')

    native_api = (ROOT / 'native/include/core/native_api.h').read_text()
    v_start = native_api.index('#if defined(__aarch64__)\ninline void *ResolveOEMVeneer')
    v_end = native_api.index('#endif', v_start) + len('#endif')
    veneer_code = native_api[v_start:v_end]

    logcat_cpp = (ROOT / 'daemon/src/main/jni/logcat.cpp').read_text()
    fw_start = logcat_cpp.index('size_t Logcat::FastWrite(')
    fw_end = logcat_cpp.index('\nvoid Logcat::LogRaw(', fw_start)
    fastwrite_code = logcat_cpp[fw_start:fw_end]

    shim_dir = out / 'include' / 'android'
    shim_dir.mkdir(parents=True, exist_ok=True)
    (shim_dir / 'log.h').write_text('#pragma once\n')

    generated = (
        HARNESS_CPP
        .replace('// PRODUCTION_VENEER', veneer_code)
        .replace('// PRODUCTION_FASTWRITE', fastwrite_code)
    )
    cpp_path = out / 'logging_test.cpp'
    bin_path = out / 'logging_test'
    cpp_path.write_text(generated)

    flags = [
        cxx, '-std=c++20', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
        '-DFMT_HEADER_ONLY=1',
        '-I' + str(out / 'include'),
        '-I' + str(ROOT / 'native/include'),
        '-I' + str(ROOT / 'external/fmt/include'),
    ]
    if supports_sanitizers(cxx, out):
        flags.append('-fsanitize=address,undefined')
        print('INFO sanitizers enabled (-fsanitize=address,undefined)')

    subprocess.run([*flags, str(cpp_path), '-o', str(bin_path)], check=True)
    subprocess.run([str(bin_path)], check=True)


if __name__ == '__main__':
    main()
