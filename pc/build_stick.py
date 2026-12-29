"""Writes everything that goes on the USB stick into one folder: CFW, the boot screen app and your packs.

    py -3.13 pc/build_stick.py --cfw CHECKOUT --release CFW-0.12.0-usb.zip --packs out/packs [--app out/bootscreen.so] OUT

CHECKOUT is the CFW source of the same version (for its script encoder and licence), the ZIP is CFW's own release.
The result holds BMW data from your unit (packs): do not share it. CFW: PolyForm Noncommercial 1.0.0, see CFW-NOTICE.md on the stick.
"""
import argparse
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RECOVERY = ROOT / 'car/stick/recovery.sh'


def encoder(cfw):
    sys.path.insert(0, str(cfw / 'tools'))
    from encdec_sh import transform
    return transform


def add_recovery(installer):
    """our part directly behind the first line of CFW's script"""
    first, _, rest = installer.partition(b'\n')
    if first != b'#!/bin/ksh' or b'\r' in rest or b'CFW installer' not in rest:
        raise SystemExit('copie_scr.sh in the release is not the known CFW installer')
    return RECOVERY.read_bytes().replace(b'\r\n', b'\n') + rest


def check_packs(packs):
    names = sorted(p.parent.name for p in packs.glob('*/manifest.txt'))
    if 'stock' not in names or not (packs / 'unit').is_dir() or len(names) < 2:
        raise SystemExit(f'{packs}: needs unit/, stock/ and at least one more pack (pc/bootpack.py)')
    if bad := [n for n in names if not re.fullmatch('[a-z0-9-]{1,47}', n)]:
        raise SystemExit(f'bad pack name: {bad[0]}')
    if extra := sorted({p.name for p in packs.iterdir()} - {*names, 'unit'}):
        raise SystemExit(f'{packs}: incomplete or unknown: {extra[0]}')
    return names


def build(cfw, release, packs, app, out):
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f'{out} is not empty')
    names = check_packs(packs)
    transform = encoder(cfw)
    with zipfile.ZipFile(release) as z:
        for name in z.namelist():
            if not re.fullmatch(r'CFW/[\w.-]+|copie_scr\.sh|LEEME\.TXT', name):
                raise SystemExit(f'unexpected file in the release: {name}')
        z.extractall(out)
    (out / 'copie_scr.sh').write_bytes(transform(add_recovery(transform((out / 'copie_scr.sh').read_bytes()))))
    for name in ('LICENSE.md', 'NOTICE.md'):
        shutil.copyfile(cfw / name, out / f'CFW-{name}')
    plugin = out / 'plugins/bootscreen'
    plugin.mkdir(parents=True)
    shutil.copyfile(app, plugin / 'bootscreen.so')
    for source in ('app/plugin.ini', 'app/run.sh', 'flash.sh'):
        source = ROOT / 'car' / source
        (plugin / source.name).write_bytes(source.read_bytes().replace(b'\r\n', b'\n'))
    shutil.copytree(packs, out / 'packs', copy_function=shutil.copyfile)
    return names


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--cfw', type=Path, required=True)
    parser.add_argument('--release', type=Path, required=True)
    parser.add_argument('--packs', type=Path, required=True)
    parser.add_argument('--app', type=Path, default=ROOT / 'out/bootscreen.so')
    parser.add_argument('out', type=Path, metavar='OUT')
    args = parser.parse_args(argv)
    names = build(args.cfw, args.release, args.packs, args.app, args.out)
    size = sum(f.stat().st_size for f in args.out.rglob('*') if f.is_file())
    print(f'{args.out}: {len(names)} packs, {size >> 20} MiB. Copy its content to an empty FAT32 stick.')


if __name__ == '__main__':
    main()
