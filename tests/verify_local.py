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
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]

# Above this size an asset is not worth downloading on every verification run;
# the metadata checks above still cover filename and tag.
MAX_ASSET_BYTES = 64 * 1024 * 1024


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


def _strip_cpp_comments(src: str) -> str:
    """Strip C/C++ // and /* */ comments while preserving string/char literals."""
    pattern = re.compile(
        r'("(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')|//[^\n]*|/\*.*?\*/',
        re.S,
    )
    return pattern.sub(lambda m: m.group(1) or '', src)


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
    if 'zygisk.exports.map' not in zygisk_cmake:
        print('FAIL: zygisk/src/main/cpp/CMakeLists.txt missing zygisk.exports.map')
        ok = False
    if '-Wl,--version-script=' not in zygisk_cmake:
        print('FAIL: zygisk/src/main/cpp/CMakeLists.txt does not wire -Wl,--version-script=')
        ok = False

    m = re.search(r'global:\s*(.*?)local:', zygisk_cmake, re.S)
    if not m:
        print('FAIL: zygisk.exports.map global: ... local: block missing in zygisk/src/main/cpp/CMakeLists.txt')
        ok = False
    else:
        exported = [s.strip().rstrip(';') for s in m.group(1).splitlines() if s.strip().rstrip(';')]
        if not exported:
            print('FAIL: zygisk.exports.map global: block declares no exported symbols')
            ok = False
        cpp_files = sorted((ROOT / 'zygisk/src/main/cpp').rglob('*.cpp'))
        cpp_text = '\n'.join(_strip_cpp_comments(p.read_text()) for p in cpp_files)
        macro_map = {
            'zygisk_module_entry': 'REGISTER_ZYGISK_MODULE',
            'zygisk_companion_entry': 'REGISTER_ZYGISK_COMPANION',
        }
        for sym in exported:
            macro = macro_map.get(sym)
            has_sym = bool(re.search(rf'\b{re.escape(sym)}\b', cpp_text))
            has_macro = bool(macro and re.search(rf'\b{re.escape(macro)}\b', cpp_text))
            if not has_sym and not has_macro:
                print(
                    f'FAIL: zygisk.exports.map exports undefined symbol {sym!r} '
                    '(causes lld --no-undefined-version failure)'
                )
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
    if 'mkdir -p "$MODPATH/webroot"' not in customize:
        print('FAIL: zygisk/module/customize.sh must create "$MODPATH/webroot"')
        ok = False

    webroot_dir = ROOT / 'zygisk/module/webroot'
    webroot_files = (
        sorted(
            p.relative_to(ROOT / 'zygisk/module').as_posix()
            for p in webroot_dir.rglob('*')
            if p.is_file()
        )
        if webroot_dir.is_dir()
        else []
    )
    if 'webroot/index.html' not in webroot_files:
        print('FAIL: zygisk/module/webroot/index.html is missing')
        ok = False
    if 'webroot/index.html' not in customize:
        print('FAIL: zygisk/module/customize.sh does not extract webroot/index.html')
        ok = False
    for wf in webroot_files:
        if not re.search(rf'(?<![A-Za-z0-9_./-]){re.escape(wf)}(?![A-Za-z0-9_./-])', customize):
            print(f'FAIL: zygisk/module/customize.sh does not extract {wf}')
            ok = False

    daemon_sh = (ROOT / 'zygisk/module/daemon').read_text()
    if 'daemon_boot.log' not in daemon_sh:
        print('FAIL: zygisk/module/daemon must log startup to daemon_boot.log')
        ok = False
    if any('app_process' in line and '>/dev/null 2>&1' in line for line in daemon_sh.splitlines()):
        print('FAIL: zygisk/module/daemon blindly discards app_process stdout/stderr to /dev/null')
        ok = False

    root_gradle = (ROOT / 'build.gradle.kts').read_text()
    m_cc = re.search(
        r'abstract class GitCommitCountValueSource.*?(?=\nabstract class |\nval |\Z)',
        root_gradle,
        re.S,
    )
    if not m_cc:
        print('FAIL: GitCommitCountValueSource not found in build.gradle.kts')
        ok = False
    elif 'refs/remotes/origin/master' in m_cc.group(0):
        print('FAIL: build.gradle.kts GitCommitCountValueSource still queries stale refs/remotes/origin/master')
        ok = False

    zygisk_gradle = (ROOT / 'zygisk/build.gradle.kts').read_text()
    m_prep = re.search(
        r'tasks\.register<Sync>\("prepareModuleFiles.*?(?=\n\s*val zipTask\b|\Z)',
        zygisk_gradle,
        re.S,
    )
    if not m_prep:
        print('FAIL: prepareModuleFiles task not found in zygisk/build.gradle.kts')
        ok = False
    else:
        prep_block = m_prep.group(0)
        for doc_file in ('LICENSE', 'NOTICE.md'):
            if doc_file not in prep_block:
                print(f'FAIL: zygisk/build.gradle.kts prepareModuleFiles does not package {doc_file}')
                ok = False

    if ok:
        print('PASS [Shell & Module Packaging Guards]')
    return ok


def _github_token() -> str:
    """Resolve an optional GitHub token from env vars or `gh auth token`."""
    for env_key in ('GH_TOKEN', 'GITHUB_TOKEN'):
        tok = os.environ.get(env_key, '').strip()
        if tok:
            return tok
    if shutil.which('gh'):
        for cmd in (['gh', 'auth', 'token', '-u', 'HazY-Codes'], ['gh', 'auth', 'token']):
            proc = subprocess.run(cmd, capture_output=True, text=True)
            tok = proc.stdout.strip()
            if proc.returncode == 0 and tok:
                return tok
    return ''


def _github_api_get(endpoint: str, token: str = '') -> tuple[int, object | None, str]:
    """Query GitHub REST API via curl (avoids Go DNS issues on Android hosts)."""
    if not shutil.which('curl'):
        return -1, None, 'curl not found'
    url = f'https://api.github.com/{endpoint.lstrip("/")}'
    cmd = [
        'curl', '-fsSL', '--max-time', '20',
        '-H', 'Accept: application/vnd.github+json',
        '-H', 'X-GitHub-Api-Version: 2022-11-28',
    ]
    if token:
        cmd.extend(['-H', f'Authorization: Bearer {token}'])
    cmd.append(url)
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or f'curl exited {proc.returncode}').strip()
        return proc.returncode, None, err
    try:
        return 0, json.loads(proc.stdout), ''
    except json.JSONDecodeError as e:
        return -2, None, f'invalid JSON from GitHub API: {e}'


def _gh_reachable(token: str = '') -> bool:
    """True when curl can reach GitHub API, so network-only checks can run."""
    rc, data, _ = _github_api_get('rate_limit', token)
    return rc == 0 and isinstance(data, dict) and bool(data.get('resources', {}).get('core', {}).get('limit'))


def _read_asset_module_prop(asset_info: dict):
    """Read versionCode/version out of the module.prop inside a release asset.

    Returns (code, version, skip). `code` is the module.prop versionCode string,
    `version` its version field, and `skip` means the check could not run for a
    benign reason (asset too large, no unzip) and the caller should skip only the
    asset download portion.
    Returns (None, '', False) when the download or extraction genuinely failed.
    """
    asset = asset_info.get('name', '')
    size = asset_info.get('size')
    download_url = asset_info.get('browser_download_url', '')
    if not download_url or size is None:
        print(f'SKIP: no size/download metadata for asset {asset!r}')
        return None, '', True

    if size > MAX_ASSET_BYTES:
        print(f'SKIP: asset {asset} is {size} bytes, over the '
              f'{MAX_ASSET_BYTES} byte limit for an in-CI download')
        return None, '', True

    if not shutil.which('unzip'):
        print('SKIP: unzip not available to read the asset module.prop')
        return None, '', True

    if not shutil.which('curl'):
        print('SKIP: curl not available to download the release asset')
        return None, '', True

    tmp_root = os.environ.get('TMPDIR') or None
    with tempfile.TemporaryDirectory(dir=tmp_root) as d:
        zpath = Path(d) / asset
        dl = subprocess.run(
            ['curl', '-fsSL', '--max-time', '120', '-o', str(zpath), download_url],
            capture_output=True, text=True,
        )
        if dl.returncode != 0 or not zpath.is_file() or zpath.stat().st_size == 0:
            print(f'FAIL: could not download {asset} to read its module.prop')
            return None, '', False

        prop = subprocess.run(
            ['unzip', '-p', str(zpath), 'module.prop'],
            capture_output=True, text=True,
        )
        if prop.returncode != 0 or not prop.stdout.strip():
            print(f'FAIL: {asset} has no readable module.prop')
            return None, '', False

        fields = dict(re.findall(r'^([A-Za-z0-9_]+)=(.*)$', prop.stdout, re.MULTILINE))
        return fields.get('versionCode', '').strip(), fields.get('version', '').strip(), False


def check_release_consistency(offline: bool = False) -> bool:
    """zygisk/update.json and zygisk/module/module.prop must be internally consistent
    and match the live GitHub release when online.

    This is the guard for the defect that shipped with v2.2.1: update.json
    advertised an asset filename that was not on the release, so every user who
    tapped "check for updates" was offered a nonexistent download. CI built the
    real assets under a different name and nothing caught the mismatch.
    """
    print('\n==> [Release Metadata vs Live GitHub Release]')

    update_json = ROOT / 'zygisk/update.json'
    if not update_json.is_file():
        print('FAIL: zygisk/update.json not found')
        return False
    try:
        meta = json.loads(update_json.read_text())
    except json.JSONDecodeError as e:
        print(f'FAIL: zygisk/update.json is not valid JSON: {e}')
        return False

    required = ('version', 'versionCode', 'zipUrl', 'changelog')
    missing = [k for k in required if k not in meta]
    if missing:
        print(f'FAIL: update.json missing required keys: {missing}')
        return False

    m = re.search(r'/releases/download/([^/]+)/', meta['zipUrl'])
    if not m:
        print(f"FAIL: zipUrl is not a release asset URL: {meta['zipUrl']}")
        return False
    tag, asset = m.group(1), meta['zipUrl'].rsplit('/', 1)[-1]
    is_canary_tag = (tag == f"canary-{meta['versionCode']}")

    if is_canary_tag:
        if not (meta['version'] == tag or meta['version'].endswith(f"-{tag}")):
            print(f"FAIL: canary zipUrl tag {tag!r} disagrees with version {meta['version']!r}")
            return False
    elif tag != meta['version']:
        print(f"FAIL: zipUrl is for tag {tag!r} but version says {meta['version']!r}")
        return False

    cm = re.search(r'/raw\.githubusercontent\.com/[^/]+/[^/]+/([^/]+)/', meta['changelog'])
    if not cm:
        print(f"FAIL: changelog URL is not a raw.githubusercontent.com URL: {meta['changelog']}")
        return False
    changelog_branch = cm.group(1)

    module_prop = ROOT / 'zygisk/module/module.prop'
    if not module_prop.is_file():
        print('FAIL: zygisk/module/module.prop not found')
        return False
    prop_fields = dict(re.findall(r'^([A-Za-z0-9_]+)=(.*)$', module_prop.read_text(), re.MULTILINE))
    if prop_fields.get('id', '').strip() != 'zygisk_vector':
        print(f"FAIL: zygisk/module/module.prop id is {prop_fields.get('id')!r}, expected 'zygisk_vector'")
        return False
    update_url = prop_fields.get('updateJson', '').strip()
    if not update_url:
        print('FAIL: zygisk/module/module.prop missing updateJson=')
        return False
    um = re.search(r'/raw\.githubusercontent\.com/[^/]+/[^/]+/([^/]+)/', update_url)
    if not um:
        print(f'FAIL: module.prop updateJson is not a raw.githubusercontent.com URL: {update_url}')
        return False
    update_json_branch = um.group(1)
    if update_json_branch != changelog_branch:
        print(
            f'FAIL: module.prop updateJson uses branch {update_json_branch!r}, '
            f'but update.json changelog uses branch {changelog_branch!r}'
        )
        return False

    # Validate KernelSU Modules Registry manifest (module.yaml) when present
    module_yaml = ROOT / 'module.yaml'
    if not module_yaml.is_file():
        print('FAIL: root module.yaml missing (required for KernelSU Modules Registry)')
        return False
    yaml_text = module_yaml.read_text(encoding='utf-8')
    if not re.search(r'^schemaVersion:\s*1\s*$', yaml_text, re.MULTILINE):
        print('FAIL: module.yaml must declare schemaVersion: 1')
        return False
    if not re.search(r'^id:\s*zygisk_vector\s*$', yaml_text, re.MULTILINE):
        print('FAIL: module.yaml id must match module.prop id (zygisk_vector)')
        return False
    for path_key in ('description', 'icon'):
        pm = re.search(rf'^{path_key}:\s*(\S+)\s*$', yaml_text, re.MULTILINE)
        if not pm:
            print(f'FAIL: module.yaml missing {path_key}')
            return False
        ref_path = ROOT / pm.group(1)
        if not ref_path.is_file():
            print(f'FAIL: module.yaml {path_key} points to missing file: {pm.group(1)}')
            return False

    if offline:
        print('PASS [Release Metadata (offline checks verified; live GitHub checks skipped via --offline)]')
        return True

    token = _github_token()
    if not _gh_reachable(token):
        print('SKIP: curl cannot reach the GitHub API (offline or rate-limited)')
        return True

    rc, rel_data, err = _github_api_get(f'repos/HazY-Codes/Vector-SRX/releases/tags/{tag}', token)
    if rc != 0 or not isinstance(rel_data, dict):
        detail = err.splitlines()[0] if err else f'curl exited {rc}'
        print(f'FAIL: no live GitHub release for tag {tag!r} ({detail})')
        return False

    tag_name = rel_data.get('tag_name', '')
    assets_list = rel_data.get('assets', [])
    assets = [a.get('name', '') for a in assets_list if isinstance(a, dict)]
    if asset not in assets:
        print(f"FAIL: update.json advertises asset {asset!r} but release {tag} ships: "
              f'{assets or "none"}')
        print('      Users tapping "check for updates" would be offered a nonexistent download.')
        return False

    asset_info = next(a for a in assets_list if isinstance(a, dict) and a.get('name') == asset)

    # The advertised versionCode must match the one baked into the asset's
    # module.prop. That is the half of the v2.2.1 defect a filename check cannot
    # see: the manager's updater compares integers, so a stale number silently
    # mis-orders updates without any visible error.
    built_code, built_version, skip = _read_asset_module_prop(asset_info)
    if not skip:
        if built_code is None:
            return False

        if str(meta['versionCode']) != built_code:
            print(f"FAIL: update.json versionCode {meta['versionCode']} disagrees with "
                  f"{asset}'s module.prop versionCode={built_code}")
            print('      The updater compares integers, so a stale number silently '
                  'mis-orders updates.')
            return False

        declared = re.match(r'^([^\s(]+)', built_version or '')
        if declared:
            expected_ok = (
                meta['version'] == declared.group(1)
                or (is_canary_tag and meta['version'] == f"{declared.group(1)}-{tag}")
            )
            if not expected_ok:
                print(f"FAIL: update.json version {meta['version']!r} disagrees with {asset}'s "
                      f"module.prop version {built_version!r}")
                return False

        print(f'      cross-checked against {asset}: versionCode={built_code}, '
              f'version={built_version}')

    rc_repo, repo_data, err_repo = _github_api_get('repos/HazY-Codes/Vector-SRX', token)
    if rc_repo != 0 or not isinstance(repo_data, dict):
        detail = err_repo.splitlines()[0] if err_repo else f'curl exited {rc_repo}'
        print(f'FAIL: could not fetch repository metadata for default_branch ({detail})')
        return False

    default_branch = str(repo_data.get('default_branch', '')).strip()
    if default_branch and changelog_branch != default_branch:
        print(f"FAIL: changelog URL uses branch {changelog_branch!r}, not the default "
              f'branch {default_branch!r}')
        return False
    if default_branch and update_json_branch != default_branch:
        print(f"FAIL: module.prop updateJson uses branch {update_json_branch!r}, not the default "
              f'branch {default_branch!r}')
        return False

    print(f'PASS [Release Metadata vs Live GitHub Release] '
          f'(tag {tag_name}, asset {asset}, {len(assets)} assets)')
    return True


def check_ci_status(offline: bool = False) -> bool:
    print('\n==> [GitHub Actions Core Workflow Status]')
    if offline:
        print('SKIP: GitHub Actions status check skipped (--offline)')
        return True
    token = _github_token()
    if not token:
        print('SKIP: GitHub token unavailable (GH_TOKEN/GITHUB_TOKEN/gh auth token)')
        return True
    rc, data, err = _github_api_get(
        'repos/HazY-Codes/Vector-SRX/actions/runs?branch=main&per_page=1',
        token,
    )
    if rc != 0 or not isinstance(data, dict):
        print(f'FAIL: GitHub Actions API query failed ({err})')
        return False
    runs = [r for r in data.get('workflow_runs', []) if r.get('name') == 'Core']
    if not runs:
        print('FAIL: no Core workflow runs found on branch main')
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
    parser.add_argument('--offline', action='store_true', help='Skip live GitHub API calls while running all offline checks')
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
        run_step('Host Tests: webui (KSU WebUI, theming & JS)', [sys.executable, 'tests/webui/run_tests.py']),
        check_release_consistency(offline=args.offline),
    ]
    if args.ci:
        results.append(check_ci_status(offline=args.offline))

    passed = sum(1 for r in results if r)
    total = len(results)
    print(f'\n=== Local Verification Summary: {passed}/{total} passed ===')
    return 0 if all(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
