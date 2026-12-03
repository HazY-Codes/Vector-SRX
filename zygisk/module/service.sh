#!/system/bin/sh
# Resolve the real module directory and change directory
case "$0" in
  */*) moddir_arg="${0%/*}" ;;
  *) moddir_arg="." ;;
esac
MODDIR=$(CDPATH= cd -- "$moddir_arg" && pwd -P) || exit 1
cd "$MODDIR" || exit 1

# KernelSU, APatch, and quick-reload tools may replay service.sh without rebooting.
# Always clean up any old surviving daemon and stale compiler mounts before launching.
sh "$MODDIR/emulated-soft-reboot.sh" --force

# The daemon shadows /data/resource-cache only inside a confirmed private mount
# namespace (VECTOR_SHADOW_OK=1). Leaking a shadow into the global mount
# namespace hides framework-res RRO idmaps (such as android.ext.services on GMS
# ROMs) and causes a system_server PMS boot loop across soft reboots.
unshare_bin=""
if unshare -m true 2>/dev/null; then
  unshare_bin="unshare"
else
  for bb in /data/adb/ksu/bin/busybox /data/adb/ap/bin/busybox /data/adb/magisk/busybox; do
    if [ -x "$bb" ] && "$bb" unshare -m true 2>/dev/null; then
      unshare_bin="$bb"
      break
    fi
  done
fi

if [ -n "$unshare_bin" ]; then
  shadow_child_script='
      rslave_ok=0
      if mount --make-rslave / 2>/dev/null || mount -o rslave none / 2>/dev/null; then
        rslave_ok=1
      else
        for bb in /data/adb/ksu/bin/busybox /data/adb/ap/bin/busybox /data/adb/magisk/busybox; do
          if [ -x "$bb" ]; then
            if "$bb" mount --make-rslave / 2>/dev/null || "$bb" mount -o rslave none / 2>/dev/null; then
              rslave_ok=1
              break
            fi
          fi
        done
      fi
      if [ "$rslave_ok" -eq 1 ]; then
        VECTOR_SHADOW_OK=1
        export VECTOR_SHADOW_OK
      else
        echo "vector: mount namespace stays shared; daemon starts without resource-cache shadow" >&2
        VECTOR_NO_SHADOW=1
        export VECTOR_NO_SHADOW
      fi
      if command -v setsid >/dev/null 2>&1; then
        exec setsid "$0" "$@"
      else
        exec "$0" "$@"
      fi
  '
  if [ "$unshare_bin" = "unshare" ]; then
    unshare -m /system/bin/sh -c "$shadow_child_script" "$MODDIR/daemon" "$@" &
  else
    "$unshare_bin" unshare -m /system/bin/sh -c "$shadow_child_script" "$MODDIR/daemon" "$@" &
  fi
else
  echo "vector: no private mount namespace available; daemon starts without resource-cache shadow" >&2
  if command -v setsid >/dev/null 2>&1; then
    VECTOR_NO_SHADOW=1 setsid "$MODDIR/daemon" "$@" &
  else
    VECTOR_NO_SHADOW=1 "$MODDIR/daemon" "$@" &
  fi
fi
