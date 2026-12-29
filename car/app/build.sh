#!/bin/sh
# Builds OUT (default out/bootscreen.so) with the QNX 6.3.2 SDK in Docker. Linux/WSL.
#   CFW=/path/to/cfw SDK=/path/to/qnx632-sdk sh build.sh [OUT]
set -eu
here=$(cd "$(dirname "$0")" && pwd)
out=${1:-$here/../../out/bootscreen.so}
mkdir -p "$(dirname "$out")"
docker run --rm -i --network none --platform linux/386 --entrypoint sh -v "$SDK:/sdk:ro" -v "$CFW/include:/cfw:ro" \
    -v "$here:/src:ro" bmw-cic-sh4-sdk:qnx632 -c '
set -eu
sh /usr/local/bin/setup-sdk.sh >&2
X=$QNX_HOST/usr/bin/sh-unknown-nto-qnx6.3.0
export PATH="$QNX_HOST/usr/bin:$PATH"
cp -r /cfw /src/bootscreen.c /tmp       # the old compiler cannot open files on a Windows drive
cd /tmp
echo "{ global: cicfw_module_query; local: *; };" > map
$X-gcc -m4 -ml -fPIC -Os -Wall -Icfw -c bootscreen.c -o app.o
# libgcc is linked in: its helpers have calling conventions of their own and must not come from libc
$X-ld -EL -shared -soname bootscreen.so -z defs --version-script map -o app.so app.o "$QNX_TARGET/shle/lib/libc.so.2" \
    "$($X-gcc -m4 -ml -fPIC -print-libgcc-file-name | sed "s|/[^/]*$|/pic/libgcc.a|")"
$X-strip app.so
cat app.so' > "$out.new"
python3 -c '
import sys; from pathlib import Path
sys.path.insert(0, sys.argv[1]); import check_elf
sys.exit("\n".join(check_elf.check_module(Path(sys.argv[2]))) or 0)' "$CFW/tools" "$out.new"
mv "$out.new" "$out"
ls -l "$out"
