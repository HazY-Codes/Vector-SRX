#!/usr/bin/env python3
"""Host regression tests for soft-reboot cleanup and private mount-namespace shadow gating."""
import argparse
import os
from pathlib import Path
import shutil
import stat
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[2]
MODULE_DIR = ROOT / 'zygisk/module'


def write_exec(path: Path, content: str):
    path.write_text(content)
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def pick_shell() -> str:
    for candidate in ('/system/bin/sh', shutil.which('sh'), '/bin/sh'):
        if candidate and Path(candidate).exists():
            return candidate
    raise RuntimeError('No POSIX shell found')


def stage_module(tmp: Path, shell_bin: str) -> Path:
    mod = tmp / 'mod'
    mod.mkdir(parents=True, exist_ok=True)
    for name in ('post-fs-data.sh', 'service.sh', 'emulated-soft-reboot.sh', 'daemon'):
        text = (MODULE_DIR / name).read_text()
        if shell_bin != '/system/bin/sh':
            text = text.replace('/system/bin/sh', shell_bin)
        write_exec(mod / name, text)
    return mod


def test_post_fs_data_gating(shell_bin: str):
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        mod = stage_module(tmp, shell_bin)
        marker = tmp / 'called.txt'
        write_exec(mod / 'emulated-soft-reboot.sh', f'#!{shell_bin}\necho "$KSU:$APATCH" >> "{marker}"\n')

        # Magisk (neither KSU nor APATCH): must no-op exit 0.
        env = {k: v for k, v in os.environ.items() if k not in ('KSU', 'APATCH')}
        subprocess.run([shell_bin, str(mod / 'post-fs-data.sh')], env=env, check=True)
        assert not marker.exists(), 'post-fs-data.sh ran cleanup when neither KSU nor APATCH was set'

        # KernelSU and APatch: both must invoke emulated-soft-reboot.sh.
        subprocess.run([shell_bin, str(mod / 'post-fs-data.sh')], env={**env, 'KSU': 'true'}, check=True)
        subprocess.run([shell_bin, str(mod / 'post-fs-data.sh')], env={**env, 'APATCH': 'true'}, check=True)
        lines = marker.read_text().strip().splitlines()
        assert lines == ['true:', ':true'], f'Unexpected post-fs-data invocations: {lines}'
    print('PASS post-fs-data.sh: KSU/APatch soft-reboot gating verified')


def patch_staged_stubs(text: str, bin_dir: Path) -> str:
    """Point bare unshare/mount invocations in staged test scripts at bin_dir stubs.

    Debian/Ubuntu BusyBox is compiled with CONFIG_FEATURE_SH_STANDALONE=y, which resolves
    bare applet names (`unshare`, `mount`) to built-in applets before searching `$PATH`.
    """
    return (
        text.replace('if unshare -m true', f'if "{bin_dir}/unshare" -m true')
        .replace('\n    unshare -m ', f'\n    "{bin_dir}/unshare" -m ')
        .replace(
            'if mount --make-rslave / 2>/dev/null || mount -o rslave none / 2>/dev/null;',
            f'if "{bin_dir}/mount" --make-rslave / 2>/dev/null || "{bin_dir}/mount" -o rslave none / 2>/dev/null;',
        )
        .replace('if mount -o bind ', f'if "{bin_dir}/mount" -o bind ')
    )


def run_service_case(shell_bin: str, unshare_ok: bool, mount_mode: str) -> tuple[str, bool]:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        mod = stage_module(tmp, shell_bin)
        bin_dir = tmp / 'bin'
        bin_dir.mkdir()
        env_out = tmp / 'daemon_env.txt'
        cleanup_out = tmp / 'cleanup_ran.txt'
        mount_log = tmp / 'mounts.txt'

        write_exec(mod / 'service.sh', patch_staged_stubs((mod / 'service.sh').read_text(), bin_dir))
        write_exec(mod / 'emulated-soft-reboot.sh', f'#!{shell_bin}\necho ran > "{cleanup_out}"\n')

        # Wrap the real daemon script's resource-cache shadow block by stubbing getprop/app_process/mount.
        daemon_Probe = f"""#!{shell_bin}
echo "SHADOW_OK=$VECTOR_SHADOW_OK NO_SHADOW=$VECTOR_NO_SHADOW" > "{env_out}"
if [ "$VECTOR_SHADOW_OK" = "1" ]; then
  "{bin_dir}/mount" -o bind "{mod}/.resource-cache" /data/resource-cache
fi
exit 0
"""
        write_exec(mod / 'daemon', daemon_Probe)

        if unshare_ok:
            write_exec(bin_dir / 'unshare', f"""#!{shell_bin}
if [ "$1" = "-m" ]; then shift; fi
exec "$@"
""")
        else:
            write_exec(bin_dir / 'unshare', f'#!{shell_bin}\nexit 1\n')

        write_exec(bin_dir / 'mount', f"""#!{shell_bin}
mode="{mount_mode}"
if [ "$1" = "--make-rslave" ]; then
  [ "$mode" = "busybox" ] || [ "$mode" = "both" ]
  exit $?
fi
if [ "$1" = "-o" ] && [ "$2" = "rslave" ]; then
  [ "$mode" = "toybox" ] || [ "$mode" = "both" ]
  exit $?
fi
if [ "$1" = "-o" ] && [ "$2" = "bind" ]; then
  echo "$*" >> "{mount_log}"
  exit 0
fi
exit 1
""")

        env = {
            **os.environ,
            'PATH': f'{bin_dir}:{os.environ.get("PATH", "")}',
            'KSU': 'true',
        }
        subprocess.run(
            [shell_bin, str(mod / 'service.sh')],
            env=env, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        for _ in range(40):
            if env_out.exists() and env_out.read_text().strip():
                break
            import time
            time.sleep(0.05)
        assert cleanup_out.exists(), 'service.sh did not invoke emulated-soft-reboot.sh under KSU=true'
        return env_out.read_text().strip(), mount_log.exists()


def test_service_shadow_modes(shell_bin: str):
    env_str, mounted = run_service_case(shell_bin, unshare_ok=False, mount_mode='both')
    assert env_str == 'SHADOW_OK= NO_SHADOW=1' and not mounted, (env_str, mounted)

    env_str, mounted = run_service_case(shell_bin, unshare_ok=True, mount_mode='none')
    assert env_str == 'SHADOW_OK= NO_SHADOW=1' and not mounted, (env_str, mounted)

    env_str, mounted = run_service_case(shell_bin, unshare_ok=True, mount_mode='busybox')
    assert env_str == 'SHADOW_OK=1 NO_SHADOW=' and mounted, (env_str, mounted)

    env_str, mounted = run_service_case(shell_bin, unshare_ok=True, mount_mode='toybox')
    assert env_str == 'SHADOW_OK=1 NO_SHADOW=' and mounted, (env_str, mounted)

    # Also verify real production zygisk/module/daemon never touches /data/resource-cache unless VECTOR_SHADOW_OK=1.
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        mod = stage_module(tmp, shell_bin)
        bin_dir = tmp / 'bin'
        bin_dir.mkdir()
        bind_called = tmp / 'bind_called.txt'
        write_exec(bin_dir / 'mount', f'#!{shell_bin}\necho "$*" >> "{bind_called}"\nexit 0\n')
        # Extract lines of zygisk/module/daemon up through the VECTOR_SHADOW_OK block and exit 0.
        daemon_lines = (mod / 'daemon').read_text().splitlines()
        cutoff = next(i for i, line in enumerate(daemon_lines) if 'Wait for Zygote socket' in line)
        snippet = tmp / 'daemon_head.sh'
        write_exec(snippet, patch_staged_stubs('\n'.join(daemon_lines[:cutoff] + ['exit 0', '']), bin_dir))
        base_env = {**os.environ, 'PATH': f'{bin_dir}:{os.environ.get("PATH", "")}'}
        subprocess.run([shell_bin, str(snippet)], env={**base_env, 'VECTOR_NO_SHADOW': '1'}, check=True)
        assert not bind_called.exists(), 'daemon bind-mounted /data/resource-cache without VECTOR_SHADOW_OK=1'
        subprocess.run([shell_bin, str(snippet)], env={**base_env, 'VECTOR_SHADOW_OK': '1'}, check=True)
        assert bind_called.exists() and '/data/resource-cache' in bind_called.read_text()

    print('PASS service.sh & daemon: BusyBox --make-rslave, Toybox -o rslave, and VECTOR_SHADOW_OK gating verified')


def test_emulated_soft_reboot_helpers(shell_bin: str):
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        mod = stage_module(tmp, shell_bin)

        # 1. Bare basename invocation inside MODDIR (`sh emulated-soft-reboot.sh --force`) must succeed
        #    (in our non-root sandbox, init_ns != self_ns or unreadable, so mount cleanup safely skips).
        res = subprocess.run(
            [shell_bin, 'emulated-soft-reboot.sh', '--force'],
            cwd=mod, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        assert res.returncode == 0, f'Bare $0 invocation failed: {res.stderr}'

        # 2. Unit-test helper functions extracted from production emulated-soft-reboot.sh against synthetic /proc & mountinfo.
        script = (mod / 'emulated-soft-reboot.sh').read_text()
        helpers = script[:script.index('stop_daemons ||')]
        fake_proc = tmp / 'proc'
        (fake_proc / '4242').mkdir(parents=True)
        # Field 2 is `(weird ) comm)` with embedded space and closing paren; field 22 is `987654321`.
        fields_after_comm = ['S'] + [str(i) for i in range(4, 22)] + ['987654321', '0', '0']
        (fake_proc / '4242/stat').write_text('4242 (weird ) comm) ' + ' '.join(fields_after_comm) + '\n')
        (fake_proc / '4242/cmdline').write_bytes(b'vectord\x00--debug\x00')

        helpers_patched = (
            helpers
            .replace('"/proc/$pid/', f'"{fake_proc}/$pid/')
            .replace('"/proc/$1/', f'"{fake_proc}/$1/')
        )
        probe_file = tmp / 'probe_target'
        probe_file.write_text('x')

        harness = tmp / 'helper_test.sh'
        write_exec(harness, f"""#!{shell_bin}
set -e
set -- --force
{helpers_patched}
MODDIR="{mod}"

start_val=$(process_start 4242)
[ "$start_val" = "987654321" ] || {{ echo "bad process_start: $start_val" >&2; exit 1; }}

# Real visible_mount fdinfo check on current host kernel (exercises builtin read < /proc/self/fdinfo/3):
mnt=$(visible_mount "{probe_file}")
case "$mnt" in
  ''|*[!0-9]*) echo "bad visible_mount: $mnt" >&2; exit 1 ;;
esac
""")
        subprocess.run([shell_bin, str(harness)], check=True)
    print('PASS emulated-soft-reboot.sh: bare $0 MODDIR resolution and /proc stat field-22 parser verified')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    shells = [pick_shell()]
    busybox = shutil.which('busybox')
    if busybox:
        # Also run helper & gating checks under BusyBox ash!
        print(f'INFO testing with POSIX shell {shells[0]} and BusyBox ({busybox})')
    for sh in shells:
        sh_syntax = subprocess.run([sh, '-n', *(str(MODULE_DIR / f) for f in (
            'post-fs-data.sh', 'service.sh', 'emulated-soft-reboot.sh', 'daemon', 'customize.sh', 'action.sh', 'uninstall.sh'
        ))])
        assert sh_syntax.returncode == 0
        test_post_fs_data_gating(sh)
        test_service_shadow_modes(sh)
        test_emulated_soft_reboot_helpers(sh)
    if busybox:
        with tempfile.TemporaryDirectory() as td:
            # Symlink busybox as `sh` so `#!<bb_sh>` points to a real ELF binary;
            # Linux kernels reject nested `#!` wrapper scripts with ENOEXEC.
            bb_sh = Path(td) / 'sh'
            bb_sh.symlink_to(busybox)
            test_post_fs_data_gating(str(bb_sh))
            test_service_shadow_modes(str(bb_sh))
            test_emulated_soft_reboot_helpers(str(bb_sh))
            print('PASS BusyBox ash matrix verified')


if __name__ == '__main__':
    main()
