#!/usr/bin/env python3
"""Automated local verification suite for Vector-SRX (safe for Android/Termux hosts).

Run after any change:
    python3 tests/verify_local.py
    python3 tests/verify_local.py --ci   # also check latest GitHub Actions Core run
"""
import argparse
import configparser
import json
import os
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def run_step(name: str, cmd: list[str], cwd: Path = ROOT) -> bool:
    print(f'\n==> [{name}]')
    proc = subprocess.run(cmd, cwd=cwd)
    if proc.returncode != 0:
        print(f'FAIL [{name}] (exit {proc.returncode})')
        return False
    print(f'PASS [{name}]')
    return True


def check_submodules() -> bool:
    print('\n==> [Submodule Gitlinks & Checkout]')
    gitmodules = ROOT / '.gitmodules'
    if not gitmodules.is_file():
        print('FAIL: .gitmodules not found')
        return False

    cfg = configparser.ConfigParser()
    cfg.read(gitmodules)
    expected_paths = [
        cfg[sec]['path'].strip()
        for sec in cfg.sections()
        if 'path' in cfg[sec]
    ]
    if not expected_paths:
        print('FAIL: no submodule paths parsed from .gitmodules')
        return False

    ls_files = subprocess.run(
        ['git', 'ls-files', '--stage'],
        cwd=ROOT, check=True, capture_output=True, text=True,
    ).stdout
    gitlinks = set()
    for line in ls_files.splitlines():
        if line.startswith('160000 '):
            _, path = line.split('\t', 1)
            gitlinks.add(path)

    ok = True
    for path in expected_paths:
        if path not in gitlinks:
            print(f'FAIL: {path} is NOT a 160000 gitlink in the Git index')
            ok = False
            continue
        sub_dir = ROOT / path
        if not sub_dir.is_dir() or not any(sub_dir.iterdir()):
            print(f'FAIL: {path} is empty on disk (run git submodule update --init --recursive)')
            ok = False
    if ok:
        print(f'PASS [Submodule Gitlinks & Checkout] ({len(expected_paths)} submodules verified)')
    return ok


def check_repo_hygiene() -> bool:
    print('\n==> [Repository Hygiene]')
    tracked = subprocess.run(
        ['git', 'ls-files'],
        cwd=ROOT, check=True, capture_output=True, text=True,
    ).stdout.splitlines()

    bad = [
        p for p in tracked
        if p.startswith('.agents/') or p == 'local.properties' or p.startswith('.harness/')
    ]
    if bad:
        print('FAIL: forbidden local/agent files tracked in Git:')
        for p in bad[:20]:
            print(f'  - {p}')
        return False
    print('PASS [Repository Hygiene]')
    return True


def check_cmake_and_exports() -> bool:
    print('\n==> [CMake 4.x & Zygisk Export Map Guards]')
    ok = True

    build_gradle = (ROOT / 'build.gradle.kts').read_text()
    ext_cmake = (ROOT / 'external/CMakeLists.txt').read_text()
    for token in (
        '-DCMAKE_CXX_MODULE_STD=OFF',
        '-DCMAKE_CXX_SCAN_FOR_MODULES=OFF',
        '-DFMT_MODULE=OFF',
    ):
        if token not in build_gradle:
            print(f'FAIL: build.gradle.kts missing {token}')
            ok = False

    for token in (
        'set(CMAKE_CXX_MODULE_STD OFF)',
        'set(CMAKE_CXX_SCAN_FOR_MODULES OFF)',
        'set(FMT_MODULE OFF CACHE BOOL "" FORCE)',
    ):
        if token not in ext_cmake:
            print(f'FAIL: external/CMakeLists.txt missing {token}')
            ok = False

    zygisk_cmake = (ROOT / 'zygisk/src/main/cpp/CMakeLists.txt').read_text()
    m = re.search(r'global:\s*(.*?)local:', zygisk_cmake, re.S)
    if m:
        exported = [s.strip().rstrip(';') for s in m.group(1).splitlines() if s.strip().rstrip(';')]
        cpp_text = '\n'.join(
            p.read_text() for p in (ROOT / 'zygisk/src/main/cpp').glob('*.cpp')
        )
        macro_map = {
            'zygisk_module_entry': 'REGISTER_ZYGISK_MODULE',
            'zygisk_companion_entry': 'REGISTER_ZYGISK_COMPANION',
        }
        for sym in exported:
            macro = macro_map.get(sym)
            if sym not in cpp_text and (not macro or macro not in cpp_text):
                print(f'FAIL: zygisk.exports.map exports undefined symbol {sym!r} (causes lld --no-undefined-version failure)')
                ok = False

    if ok:
        print('PASS [CMake 4.x & Zygisk Export Map Guards]')
    return ok


def check_shell_and_packaging_guards() -> bool:
    print('\n==> [Shell & Module Packaging Guards]')
    ok = True

    customize = (ROOT / 'zygisk/module/customize.sh').read_text()
    if any('sed -i' in line and 'daemon.apk' in line for line in customize.splitlines()):
        print('FAIL: zygisk/module/customize.sh must not binary-patch daemon.apk with sed -i')
        ok = False
    if 'dex2oat.token' not in customize:
        print('FAIL: zygisk/module/customize.sh must write dex2oat.token')
        ok = False

    daemon_sh = (ROOT / 'zygisk/module/daemon').read_text()
    if 'daemon_boot.log' not in daemon_sh:
        print('FAIL: zygisk/module/daemon must log startup to daemon_boot.log')
        ok = False
    if any('app_process' in line and '>/dev/null 2>&1' in line for line in daemon_sh.splitlines()):
        print('FAIL: zygisk/module/daemon blindly discards app_process stdout/stderr to /dev/null')
        ok = False

    if ok:
        print('PASS [Shell & Module Packaging Guards]')
    return ok


def check_ci_status() -> bool:
    print('\n==> [GitHub Actions Core Workflow Status]')
    tok_proc = subprocess.run(
        ['gh', 'auth', 'token', '-u', 'HazY-Codes'],
        capture_output=True, text=True,
    )
    token = tok_proc.stdout.strip()
    if not token:
        print('SKIP: gh auth token for HazY-Codes unavailable')
        return True
    curl_proc = subprocess.run(
        [
            'curl', '-sS',
            '-H', f'Authorization: Bearer {token}',
            '-H', 'Accept: application/vnd.github+json',
            'https://api.github.com/repos/HazY-Codes/Vector-SRX/actions/runs?per_page=3',
        ],
        capture_output=True, text=True,
    )
    if curl_proc.returncode != 0:
        print(f'FAIL: curl exited {curl_proc.returncode}')
        return False
    data = json.loads(curl_proc.stdout)
    runs = [r for r in data.get('workflow_runs', []) if r.get('name') == 'Core']
    if not runs:
        print('FAIL: no Core workflow runs found')
        return False
    latest = runs[0]
    print(
        f"Latest Core run: id={latest['id']} sha={latest['head_sha'][:8]} "
        f"status={latest['status']} conclusion={latest['conclusion']} url={latest['html_url']}"
    )
    return latest['conclusion'] in (None, 'success')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--ci', action='store_true', help='Also query latest GitHub Actions Core run status')
    args = parser.parse_args()

    results = [
        check_submodules(),
        check_repo_hygiene(),
        check_cmake_and_exports(),
        check_shell_and_packaging_guards(),
        run_step('Translations (manager)', [sys.executable, 'manager/tools/check_translations.py', 'manager/src/main/res']),
        run_step('Translations (daemon)', [sys.executable, 'manager/tools/check_translations.py', 'daemon/src/main/res']),
        run_step('Host Tests: logging (ASan/UBSan)', [sys.executable, 'tests/logging/run_tests.py']),
        run_step('Host Tests: policy (C++ & Kotlin)', [sys.executable, 'tests/policy/run_tests.py']),
        run_step('Host Tests: legacy (Samsung One UI)', [sys.executable, 'tests/legacy/run_tests.py']),
        run_step('Host Tests: softreboot (POSIX & BusyBox)', [sys.executable, 'tests/softreboot/run_tests.py']),
        run_step('Host Tests: assistant (mountinfo policy)', [sys.executable, 'tests/assistant/run_tests.py']),
        run_step('Host Tests: lateinject (late-inject & soft-reboot hooks)', [sys.executable, 'tests/lateinject/run_tests.py']),
    ]
    if args.ci:
        results.append(check_ci_status())

    passed = sum(1 for r in results if r)
    total = len(results)
    print(f'\n=== Local Verification Summary: {passed}/{total} passed ===')
    return 0 if all(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
