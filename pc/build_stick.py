"""Writes everything that goes on the USB stick into one folder: the menu, the flasher and your packs.

    py -3.13 pc/build_stick.py --packs out/packs [--menu out] OUT

--menu is the folder with the two programs that car/menu/build.sh makes (menu, restart).
The result holds BMW data from your unit (packs): do not share it.
"""
import argparse
import re
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ('car/stick/stick.sh', 'car/stick/run.sh', 'car/flash.sh')


def transform(data):
    """encodes and decodes copie_scr.sh, as the unit's proc_scriptlauncher expects it (after aa/tools/encdec_sh.py of AAPlugin, see NOTICE)"""
    seed, out = 0x001BE3AC, bytearray()
    for n in range(len(data) + 1):
        if n:                                                                       # the first number is not used
            out.append(data[n - 1] ^ seed & 0xff)
        r = seed >> 1 | (seed & 1) << 31
        r = r + (r >> 16 & 0xff) & 0xffffffff
        seed = r - ((r >> 8 & 0xff) << 16) & 0xffffffff
    return bytes(out)


def check_packs(packs):
    names = sorted(p.parent.name for p in packs.glob('*/manifest.txt'))
    if 'stock' not in names or not (packs / 'unit').is_dir() or len(names) < 2:
        raise SystemExit(f'{packs}: needs unit/, stock/ and at least one more pack (pc/bootpack.py)')
    if bad := [n for n in names if not re.fullmatch('[a-z0-9-]{1,47}', n)]:
        raise SystemExit(f'bad pack name: {bad[0]}')
    if extra := sorted({p.name for p in packs.iterdir()} - {*names, 'unit'}):
        raise SystemExit(f'{packs}: incomplete or unknown: {extra[0]}')
    return names


def build(packs, menu, out):
    # first read and check everything, then write
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f'{out} is not empty')
    names = check_packs(packs)
    files = {}
    for name in ('menu', 'restart'):
        files[f'BOOTSCREEN/{name}'] = data = (menu / name).read_bytes() if (menu / name).is_file() else b''
        if data[:6] != b'\x7fELF\x01\x01' or data[18:20] != b'\x2a\x00':            # 32 bit, little endian, SuperH
            raise SystemExit(f'{menu / name}: missing, or not a program for the unit (car/menu/build.sh)')
    stick, run, flash = ((ROOT / name).read_bytes().replace(b'\r\n', b'\n') for name in SCRIPTS)
    files |= {'copie_scr.sh': transform(stick), 'BOOTSCREEN/run.sh': run, 'BOOTSCREEN/flash.sh': flash}
    files |= {f'BOOTSCREEN/{name}.txt': (ROOT / name).read_bytes() for name in ('LICENSE', 'NOTICE')}
    for name, data in files.items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_bytes(data)
    shutil.copytree(packs, out / 'packs', copy_function=shutil.copyfile)
    return names


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--packs', type=Path, required=True)
    parser.add_argument('--menu', type=Path, default=ROOT / 'out')
    parser.add_argument('out', type=Path, metavar='OUT')
    args = parser.parse_args(argv)
    names = build(args.packs, args.menu, args.out)
    size = sum(f.stat().st_size for f in args.out.rglob('*') if f.is_file())
    print(f'{args.out}: {len(names)} packs, {size >> 20} MiB. Copy its content to an empty FAT32 stick.')


if __name__ == '__main__':
    main()
