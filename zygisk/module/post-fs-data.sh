#!/system/bin/sh

# On the first emulated soft reboot after upgrading from a build without
# emulated-soft-reboot.sh, KernelSU promotes modules_update before post-fs-data
# and restarts Android after this stage returns. Run cleanup here as well.
[ "$KSU" = true ] || [ "$APATCH" = true ] || exit 0
case "$0" in
    */*) moddir_arg="${0%/*}" ;;
    *) moddir_arg="." ;;
esac
MODDIR=$(CDPATH= cd -- "$moddir_arg" && pwd -P) || exit 1
exec sh "$MODDIR/emulated-soft-reboot.sh"
