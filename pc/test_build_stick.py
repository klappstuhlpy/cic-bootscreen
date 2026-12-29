"""Test for build_stick.py and car/stick/recovery.sh with made-up files. No BMW data, no CFW needed.

    python -m unittest -v test_build_stick      (the recovery part needs Linux/WSL and mksh: PATH or $KSH_BIN)
"""
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

import build_stick

KSH = os.environ.get('KSH_BIN') or shutil.which('mksh')
INSTALLER = b'#!/bin/ksh\n# CFW installer\necho installer >> "$T/calls"\n'


def flip(data):
    return bytes(b ^ 0x55 for b in data)


class Stick(unittest.TestCase):
    def setUp(self):
        self.t = t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t)
        for name in ('stock', 'nbt'):
            (t / 'packs' / name).mkdir(parents=True)
            (t / 'packs' / name / 'manifest.txt').write_text('format=1\n')
        (t / 'packs/unit').mkdir()
        (t / 'cfw').mkdir()
        for name in ('LICENSE.md', 'NOTICE.md'):
            (t / 'cfw' / name).write_text('Required Notice')
        (t / 'app.so').write_bytes(b'app')
        self.release({'copie_scr.sh': flip(INSTALLER), 'CFW/cfwtool': b'tool'})
        old = build_stick.encoder
        build_stick.encoder = lambda cfw: flip
        self.addCleanup(setattr, build_stick, 'encoder', old)

    def release(self, files):
        with zipfile.ZipFile(self.t / 'cfw.zip', 'w') as z:
            for name, data in files.items():
                z.writestr(name, data)

    def build(self):
        return build_stick.build(self.t / 'cfw', self.t / 'cfw.zip', self.t / 'packs', self.t / 'app.so', self.t / 'out')

    def test_tree(self):
        self.assertEqual(self.build(), ['nbt', 'stock'])
        files = {p.relative_to(self.t / 'out').as_posix() for p in (self.t / 'out').rglob('*') if p.is_file()}
        self.assertEqual(files, {'copie_scr.sh', 'CFW/cfwtool', 'CFW-LICENSE.md', 'CFW-NOTICE.md', 'packs/nbt/manifest.txt',
                                 'packs/stock/manifest.txt', *(f'plugins/bootscreen/{n}' for n in
                                                               ('bootscreen.so', 'plugin.ini', 'run.sh', 'flash.sh'))})
        script = flip((self.t / 'out/copie_scr.sh').read_bytes())
        self.assertTrue(script.startswith(b'#!/bin/ksh\n') and script.endswith(INSTALLER[11:]) and b'\r' not in script)

    def test_refuses(self):
        self.release({'copie_scr.sh': flip(b'#!/bin/ksh\nsomething else'), 'CFW/cfwtool': b''})
        with self.assertRaises(SystemExit):
            self.build()
        shutil.rmtree(self.t / 'out')
        self.release({'../evil': b''})
        with self.assertRaises(SystemExit):
            self.build()
        (self.t / 'packs/half').mkdir()
        with self.assertRaises(SystemExit):
            build_stick.check_packs(self.t / 'packs')
        (self.t / 'packs/half').rmdir()
        shutil.rmtree(self.t / 'packs/nbt')
        with self.assertRaises(SystemExit):
            build_stick.check_packs(self.t / 'packs')

    def run_stick(self, recovery, check, apply=0, lock=False):
        """the finished script with its paths moved into the temporary folder; what it called"""
        t = self.t
        shutil.rmtree(t / 'out', ignore_errors=True)
        self.build()
        root = t / 'root'
        shutil.rmtree(root, ignore_errors=True)
        for folder in ('tmp', 'usr/HBproject', 'mnt/hbuser', 'dev/shmem'):
            (root / folder).mkdir(parents=True)
        (root / 'fs').mkdir()
        (t / 'out').rename(root / 'mnt/umass00100t12')
        stick = root / 'mnt/umass00100t12'
        (stick / 'plugins/bootscreen/flash.sh').write_text(
            'echo "$2 $3 $4 ${BOOT_DEV:-}" >> "$T/calls"; [ $2 = check ] && exit %d; exit %d\n' % (check, apply))
        (stick / 'CFW/cfwtool').write_text(f'#!{KSH}\necho "$1" >> "$T/calls"\n')
        if recovery:
            (root / 'usr/HBproject/Bootloader').touch()
        if lock:
            (root / 'dev/shmem/bootscreen.lock').touch()
        script = flip((stick / 'copie_scr.sh').read_bytes()).decode()
        for path in ('/usr/HBproject/', '/fs/usb', '/mnt/umass', '/mnt/hbuser', '/dev/shmem/', '/tmp/bootscreen'):
            self.assertIn(path, script)
            script = script.replace(path, f'{root}{path}')
        script = script.replace('PATH=/bin:', f'PATH={t}/bin:/bin:').replace('/bin/ksh ', KSH + ' ')
        (t / 'bin').mkdir(exist_ok=True)
        if not (t / 'bin/ksh').exists():
            (t / 'bin/ksh').symlink_to(KSH)
        (t / 'script').write_text(script)
        (t / 'calls').write_text('')
        subprocess.run([KSH, t / 'script'], env={'T': str(t), 'PATH': f'{t}/bin:/usr/bin:/bin', 'BOOT_DEV': 'bad'}, timeout=60)
        return [line.strip() for line in (t / 'calls').read_text().splitlines()]

    @unittest.skipUnless(KSH, 'needs mksh')
    def test_script(self):
        self.assertEqual(self.run_stick(False, 0), ['installer'])
        self.assertEqual(self.run_stick(False, 0, lock=True), [])                   # flasher running: CFW must not restart the unit
        self.assertEqual(self.run_stick(True, 3), ['check', 'apply stock yes', 'sysreboot'])
        self.assertEqual(self.run_stick(True, 3, apply=3), ['check', 'apply stock yes'])
        for code in (0, 1, 4, 5):                                                   # not in recovery mode, or not known: hands off
            self.assertEqual(self.run_stick(True, code), ['check'])


if __name__ == '__main__':
    unittest.main()
