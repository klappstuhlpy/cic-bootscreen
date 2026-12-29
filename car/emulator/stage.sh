#!/bin/sh
# Turns a finished stick tree into a copy for the emulator that works on a fake flash made of ordinary files. Linux/WSL, Docker.
#   SDK=/path/to/qnx632-sdk sh stage.sh STICK OUT
# OUT/stick goes to /mnt/hbuser/stick of the emulated unit (link /fs/usb0 to it), OUT/fakeflash to /mnt/hbuser/fakeflash.
# In the copy every script points to /mnt/hbuser/fakeflash. Never put OUT on a real stick all the same.
# copie_scr.plain.sh is the same as copie_scr.sh, to be started by hand: ksh /fs/usb0/copie_scr.plain.sh /fs/usb0
set -eu
here=$(cd "$(dirname "$0")" && pwd)
stick=$1 out=$2
[ ! -e "$out" ] || { echo "$out exists"; exit 1; }
mkdir -p "$out/fakeflash/tools"
cp -r "$stick" "$out/stick"

f=/mnt/hbuser/fakeflash
fake() {
    sed "s|^\( *\)unset BOOT_.*|\1BOOT_DEV=$f/fs0 BOOT_TOOLS=$f/tools; export BOOT_DEV BOOT_TOOLS     # EMULATOR ONLY|; s|/dev/fs0|$f/fs0|g" "$1"
}
fake "$here/../stick/run.sh" > "$out/stick/BOOTSCREEN/run.sh"
fake "$here/../stick/stick.sh" > "$out/stick/copie_scr.plain.sh"
fake "$here/../flash.sh" > "$out/stick/BOOTSCREEN/flash.sh"
for x in BOOTSCREEN/run.sh copie_scr.plain.sh; do
    grep -q 'EMULATOR ONLY' "$out/stick/$x"
done
if grep -l '/dev/fs0' "$out/stick/copie_scr.plain.sh" "$out/stick/BOOTSCREEN"/*.sh; then exit 1; fi
(cd "$here/../../pc" && python3 -c '
import sys, build_stick
sys.stdout.buffer.write(build_stick.transform(sys.stdin.buffer.read()))') < "$out/stick/copie_scr.plain.sh" > "$out/stick/copie_scr.sh"

p=$stick/packs
d=$out/fakeflash
# fs0: the chip up to the end of the splash sectors, then the first bytes of the next image; fs0p1 (a file system) can be anything
head -c 786432 /dev/zero | tr '\0' x > "$d/fs0p1"
{ cat "$p/unit/fs0p0-head.bin" "$p/stock/fpga.bin" "$p/unit/fs0p0-tail.bin" "$d/fs0p1" "$p/unit/fs0p2-head.bin" "$p/stock/original.bin"
  head -c 4096 /dev/zero | tr '\0' i; } > "$d/fs0"
[ "$(wc -c < "$d/fs0")" = $((0x740000 + 4096)) ]
cp "$p/unit/fs0p4.bin" "$d/fs0p4"

docker run --rm -i --network none --platform linux/386 --entrypoint sh -v "$SDK:/sdk:ro" bmw-cic-sh4-sdk:qnx632 -c '
set -eu
sh /usr/local/bin/setup-sdk.sh >&2
export PATH="$QNX_HOST/usr/bin:$PATH"
cd /tmp
cat > flashit.c
sh-unknown-nto-qnx6.3.0-gcc -m4 -O2 -Wall flashit.c -o flashit -lgcc -L"$QNX_TARGET/shle/lib" -lc
cat flashit' < "$here/flashit.c" > "$d/tools/flashit"
chmod 755 "$d/tools/flashit"
ls -l "$d" "$d/tools"
