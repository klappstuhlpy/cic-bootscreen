"""Checks a finished stick folder, or a read-back of the stick, before it goes into the car. Only reads.

    py -3.13 pc/verify_stick.py STICK [FS0.IMG]

The unit itself can only compare files with each other. This also checks the hashes in the manifests, the checksums of the boot
image with each picture in it, that only the two splash pictures differ, and with FS0.IMG that the packs belong to that dump.
"""
import hashlib
import sys
from pathlib import Path

import bootpack as b
import build_stick as s


def need(ok, what):
    if not ok:
        raise b.Refused(what)


def verify(stick, dump=None):
    for name, source in (('copie_scr.sh', 'car/stick/stick.sh'), ('BOOTSCREEN/run.sh', 'car/stick/run.sh'),
                         ('BOOTSCREEN/flash.sh', 'car/flash.sh')):
        data = (stick / name).read_bytes()
        if name == 'copie_scr.sh':
            data = s.transform(data)                            # XOR: the same function decodes
        need(data == (s.ROOT / source).read_bytes().replace(b'\r\n', b'\n'), f'{name} is not {source} of this checkout')
    for name in ('menu', 'restart'):
        data = (stick / 'BOOTSCREEN' / name).read_bytes()
        need(data[:6] == b'\x7fELF\x01\x01' and data[18:20] == b'\x2a\x00', f'{name} is not a program for the unit')

    packs = stick / 'packs'
    names = s.check_packs(packs)
    unit = {name: (packs / 'unit' / name).read_bytes() for name in b.UNIT}
    for name, (start, end) in b.UNIT.items():
        need(len(unit[name]) == end - start, f'unit/{name} has a wrong size')
    head = unit['fs0p2-head.bin']
    fpga, original = ((packs / 'stock' / f'{n}.bin').read_bytes() for n in ('fpga', 'original'))
    need(fpga[:4] == b'.HDG' and len(fpga) == b.SECTOR, 'stock/fpga.bin is not the FPGA sector')
    copy_at = b.FPGA_COPY - (b.FPGA + b.SECTOR)
    need((packs / 'stock' / 'fpga-notag.bin').read_bytes() == b'\xff' * 4 + fpga[4:], 'stock/fpga-notag.bin does not fit fpga.bin')
    need(unit['fs0p0-tail.bin'][copy_at:copy_at + b.SECTOR] == fpga, 'stock/fpga.bin differs from its recovery copy')
    need(b.unpack(unit['fs0p4.bin'], b.EMERGENCY - b.UNIT['fs0p4.bin'][0]).mark == 3, 'no recovery system in unit/fs0p4.bin')
    stock = b.unpack(head + original, 0)
    where = b.files(stock.ifs)
    for name in b.SPLASH:
        at, size = where[name]
        b.check_splash(name, stock.ifs[at:at + size])

    for name in names:
        folder = packs / name
        manifest = dict(line.split('=', 1) for line in (folder / 'manifest.txt').read_text('ascii').splitlines())
        need(manifest.get('name') == name, f'{name}: wrong name in the manifest')
        parts = {p: (folder / f'{p}.bin').read_bytes() for p in ('original', 'patched', 'fpga')}
        for part, data in parts.items():
            need(hashlib.sha256(data).hexdigest() == manifest.get(part + '_sha256'), f'{name}/{part}.bin is damaged')
        need(parts['original'] == original and parts['fpga'] == fpga, f'{name}: built from another backup')
        need((folder / 'patched.chk').read_bytes() == parts['patched'], f'{name}: patched.chk differs')
        need(len(parts['patched']) == b.END - b.START, f'{name}: wrong size')
        image = b.unpack(head + parts['patched'], 0)            # all three checksums
        need(b.files(image.ifs) == where and image.stored == stock.stored, f'{name}: the files in the image moved')
        same = bytearray(image.ifs)
        for splash in b.SPLASH:
            at, size = where[splash]
            same[at:at + size] = stock.ifs[at:at + size]
        need(same[:-4] == stock.ifs[:-4], f'{name}: more than the two pictures differs')
        need(name != 'stock' or parts['patched'] == original, 'stock/patched.bin is not the original')

    if dump:
        flash = dump.read_bytes()
        b.check_flash(flash)
        for name, (start, end) in b.UNIT.items():
            need(unit[name] == flash[start:end], f'unit/{name} is not from this dump')
        need(original == flash[b.START:b.END] and fpga == flash[b.FPGA:b.FPGA + b.SECTOR], 'stock is not from this dump')
    return names


if __name__ == '__main__':
    if len(sys.argv) not in (2, 3):
        raise SystemExit(__doc__)
    try:
        found = verify(*map(Path, sys.argv[1:]))
    except (b.Refused, OSError, KeyError, ValueError) as e:
        raise SystemExit(f'BAD: {e}')
    print(f'OK: {len(found)} packs' + (', from this dump' if len(sys.argv) == 3 else ''))
