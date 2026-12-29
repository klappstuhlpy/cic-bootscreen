#!/bin/sh
# Builds out/menu and out/restart with the QNX 6.3.2 SDK in Docker. Linux/WSL.
#   SDK=/path/to/qnx632-sdk sh build.sh [OUTDIR]
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=${1:-$here/../../out}
mkdir -p "$out"
docker run --rm -i --network none --platform linux/386 --entrypoint sh -v "$SDK:/sdk:ro" -v "$here:/src:ro" bmw-cic-sh4-sdk:qnx632 -c '
set -eu
sh /usr/local/bin/setup-sdk.sh >&2
export PATH="$QNX_HOST/usr/bin:$PATH"
X=sh-unknown-nto-qnx6.3.0
cp /src/*.c /src/*.h /tmp       # the old compiler cannot open files on a Windows drive
cd /tmp
# libgf and the client library of the layer manager are on the unit: libraries with only the names, for the linker
stub() {
    lib=$1; shift
    for name; do echo "void $name(void) {}"; done > stub.c
    $X-gcc -m4 -ml -fPIC -c stub.c -o stub.o
    $X-ld -EL -shared -soname "$lib" -o "$lib" stub.o
}
L=libproject_qnxapp_collect_srvlayermanager_client.so
stub $L lmgrComponentConnect lmgrComponentDisconnect lmgrRegisterDisplayable lmgrUnregisterDisplayable lmgrGetVfb lmgrUpdateVfb \
    lmgrShowDisplayables
stub libgf.so.1 gf_dev_attach gf_display_attach gf_surface_attach_by_sid gf_surface_get_info gf_surface_free gf_context_create \
    gf_context_set_surface gf_context_set_fgcolor gf_draw_begin gf_draw_end gf_draw_rect gf_draw_flush
F="-m4 -ml -std=gnu99 -D_QNX_SOURCE -Os -Wall"
$X-gcc $F -c menu.c -o menu.o
$X-gcc $F -c restart.c -o restart.o
$X-gcc -m4 -ml menu.o $L libgf.so.1 -L"$QNX_TARGET/shle/lib" -o menu
$X-gcc -m4 -ml restart.o -L"$QNX_TARGET/shle/lib" -o restart
$X-strip menu restart
$X-objdump -p menu restart | grep NEEDED >&2
tar cf - menu restart' > "$out/menu.tar"
tar xf "$out/menu.tar" -C "$out" menu restart
rm "$out/menu.tar"
ls -l "$out/menu" "$out/restart"
