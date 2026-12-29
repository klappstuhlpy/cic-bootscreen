"""Writes everything that goes on the USB stick into one folder: CFW, the boot screen app and your packs.

    py -3.13 pc/build_stick.py --cfw CHECKOUT --release CFW-0.12.0-usb.zip --packs out/packs [--app out/bootscreen.so] OUT

CHECKOUT is the CFW source of the same version (for its script encoder and licence), the ZIP is CFW's own release.
The result holds BMW data from your unit (packs): do not share it. CFW: PolyForm Noncommercial 1.0.0, see CFW-NOTICE.md on the stick.
"""
import argparse
import re
import shutil
import sys
import time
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


def check_version(cfw, installer):
    checkout = re.search(r'#define CF_VERSION_TEXT "CFW ([^"]+)"', (cfw / 'src/runtime/runtime.c').read_text(encoding='utf-8'))
    release = re.search(rb'"CFW installer ([^"]+)"', installer)
    if not checkout or not release or checkout[1] != release[1].decode():
        raise SystemExit(f'CFW versions differ: checkout {checkout and checkout[1]}, release {release and release[1].decode()}')


def new_version(ini):
    """CFW only replaces an installed app by a higher version (numbers, at most four): 0.1.<date>.<time>, UTC"""
    now = time.gmtime()
    number = f'{int(time.strftime("%Y%m%d", now))}.{int(time.strftime("%H%M%S", now))}'
    ini, n = re.subn(rb'(?m)^(version=\d+\.\d+)\.\d+$', rb'\1.' + number.encode(), ini)
    if n != 1:
        raise SystemExit('plugin.ini: no version')
    return ini


def build(cfw, release, packs, app, out):
    # first read and check everything, then write
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f'{out} is not empty')
    names = check_packs(packs)
    transform = encoder(cfw)
    files = {f'CFW-{name}': (cfw / name).read_bytes() for name in ('LICENSE.md', 'NOTICE.md')}
    with zipfile.ZipFile(release) as z:
        for name in z.namelist():
            if not re.fullmatch(r'CFW/[\w.-]+|copie_scr\.sh|LEEME\.TXT', name):
                raise SystemExit(f'unexpected file in the release: {name}')
            files[name] = z.read(name)
    installer = transform(files.get('copie_scr.sh', b''))
    files['copie_scr.sh'] = transform(add_recovery(installer))
    check_version(cfw, installer)
    files['plugins/bootscreen/bootscreen.so'] = app.read_bytes()
    for source in ('app/plugin.ini', 'app/run.sh', 'flash.sh'):
        source = ROOT / 'car' / source
        files[f'plugins/bootscreen/{source.name}'] = source.read_bytes().replace(b'\r\n', b'\n')
    files['plugins/bootscreen/plugin.ini'] = new_version(files['plugins/bootscreen/plugin.ini'])
    for name, data in files.items():
        (out / name).parent.mkdir(parents=True, exist_ok=True)
        (out / name).write_bytes(data)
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
