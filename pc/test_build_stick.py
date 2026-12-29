"""Test for build_stick.py and car/stick/recovery.sh with made-up files. No BMW data, no CFW needed.

    python -m unittest -v test_build_stick      (the recovery part needs Linux/WSL and mksh: PATH or $KSH_BIN)
"""
import os
import re
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path

import build_stick

KSH = os.environ.get('KSH_BIN') or shutil.which('mksh')
FPGA = (b'.HDG' + bytes(range(1, 253)) * 1041)[:0x40000]
INSTALLER = b'#!/bin/ksh\n: "CFW installer 1.2.3"\necho installer >> "$T/calls"\n'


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
        (t / 'cfw/src/runtime').mkdir(parents=True)
        self.version('1.2.3')
        (t / 'app.so').write_bytes(b'app')
        self.release({'copie_scr.sh': flip(INSTALLER), 'CFW/cfwtool': b'tool'})
        old = build_stick.encoder
        build_stick.encoder = lambda cfw: flip
        self.addCleanup(setattr, build_stick, 'encoder', old)

    def version(self, text):
        (self.t / 'cfw/src/runtime/runtime.c').write_text(f'#define CF_VERSION_TEXT "CFW {text}"\n')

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
        ini = (self.t / 'out/plugins/bootscreen/plugin.ini').read_text()
        version = re.search(r'(?m)^version=(\d+)\.(\d+)\.(\d+)\.(\d+)$', ini)      # what CFW can compare
        self.assertGreater([int(n) for n in version.groups()], [0, 1, 20260101, 0])
        self.assertTrue(all(int(n) < 2 ** 31 and str(int(n)) == n for n in version.groups()))

    def test_refuses(self):
        self.release({'copie_scr.sh': flip(b'#!/bin/ksh\nsomething else'), 'CFW/cfwtool': b''})
        with self.assertRaises(SystemExit):
            self.build()
        self.release({'copie_scr.sh': flip(INSTALLER), 'CFW/cfwtool': b''})
        self.version('1.2.4')
        with self.assertRaises(SystemExit):
            self.build()
        self.release({'../evil': b''})
        with self.assertRaises(SystemExit):
            self.build()
        (self.t / 'packs/half').mkdir()
        with self.assertRaises(SystemExit):
            build_stick.check_packs(self.t / 'packs')
        self.assertFalse((self.t / 'out').exists())                                 # a refusal leaves nothing behind
        (self.t / 'packs/half').rmdir()
        shutil.rmtree(self.t / 'packs/nbt')
        with self.assertRaises(SystemExit):
            build_stick.check_packs(self.t / 'packs')

    def run_stick(self, recovery, check, apply=0, files=None, pull=False, fpga=None):
        """the finished script with its paths moved into the temporary folder; what it called"""
        t = self.t
        shutil.rmtree(t / 'out', ignore_errors=True)
        self.build()
        root = t / 'root'
        shutil.rmtree(root, ignore_errors=True)
        for folder in ('tmp', 'usr/HBproject', 'mnt/hbuser/bootscreen', 'dev/shmem'):
            (root / folder).mkdir(parents=True)
        (root / 'fs').mkdir()
        (t / 'out').rename(root / 'mnt/umass00100t12')
        if not recovery:
            (root / 'fs/usb0').symlink_to(root / 'mnt/umass00100t12')
        stick = root / 'mnt/umass00100t12'
        (stick / 'plugins/bootscreen/flash.sh').write_text(
            'echo "$2 $3 $4 ${BOOT_DEV:-}" >> "$T/calls"; [ $2 = check ] || exit %d\n%s\nexit %d\n'
            % (apply, f'mv {stick} {t}/pulled' if pull else '', check))
        (stick / 'CFW/cfwtool').write_text(f'#!{KSH}\necho "$1" >> "$T/calls"\n')
        if recovery:
            (root / 'usr/HBproject/Bootloader').touch()
        for name, text in (files or {}).items():
            (root / name).write_text(text)
        if fpga is not None:                                                        # the start of the flash, and of the backup
            (stick / 'packs/unit/fs0p0-head.bin').write_bytes(b'p' * 0x40000)
            (stick / 'packs/stock/fpga.bin').write_bytes(FPGA)
            (root / 'dev/fs0').write_bytes(b'p' * 0x40000 + fpga + b'behind it')
        script = flip((stick / 'copie_scr.sh').read_bytes()).decode()
        for path in ('/usr/HBproject/', '/fs/usb', '/mnt/umass', '/mnt/hbuser', '/dev/shmem/', '/dev/fs0', '/tmp/bootscreen'):
            self.assertIn(path, script)
            script = script.replace(path, f'{root}{path}')
        script = script.replace('PATH=/bin:', f'PATH={t}/bin:/bin:').replace('/bin/ksh ', KSH + ' ')
        (t / 'bin').mkdir(exist_ok=True)
        if not (t / 'bin/ksh').exists():
            (t / 'bin/ksh').symlink_to(KSH)
        (t / 'script').write_text(script)
        (t / 'calls').write_text('')
        subprocess.run([KSH, t / 'script'], env={'T': str(t), 'PATH': f'{t}/bin:/usr/bin:/bin', 'BOOT_DEV': 'bad'}, timeout=60)
        log = stick / 'recovery.txt'
        self.log = log.read_text() if log.exists() else ''
        log = root / 'fs/usb0/installer.txt'
        self.why = log.read_text() if log.exists() else ''
        shutil.rmtree(t / 'pulled', ignore_errors=True)
        return [line.strip() for line in (t / 'calls').read_text().splitlines()]

    @unittest.skipUnless(KSH, 'needs mksh')
    def test_script(self):
        self.assertEqual(self.run_stick(False, 0), ['installer'])
        marker = self.t / 'root/dev/shmem/bootscreen.installer'
        self.assertTrue(marker.read_text().strip().isdigit())                       # for run.sh
        # CFW must not restart the unit: flasher running, half written picture (exit code 4), run that has just begun or was killed
        state = 'dev/shmem/bootscreen.state'
        for files in ({'dev/shmem/bootscreen.lock': ''}, {'mnt/hbuser/bootscreen/writing': ''}, {state: 'RUN 5 apply x\nBEFORE 0\n'}):
            self.assertEqual(self.run_stick(False, 0, files=files), [], files)
            self.assertEqual(self.why.count('\n'), 1, files)
            self.assertIn('not installed: ', self.why)
        # nor while a warning shows: broken picture, no result, refused (5) after an earlier warning
        for before, end, runs in ((0, '0', 1), (4, '0', 1), (0, '1', 1), (0, '2', 1), (0, '3', 1), (0, '5', 1),
                                  (0, '4', 0), (0, '6', 0), (0, '137', 0), (0, '255', 0), (3, '5', 0), (4, '5', 0), (5, '5', 0),
                                  (255, '5', 0), ('', '5', 0), (0, '', 0)):
            text = f'RUN 5 apply x\nBEFORE {before}\nREFUSED: why\nEND {end}\n'
            self.assertEqual(self.run_stick(False, 0, files={state: text}), ['installer'] * runs, text)
            self.assertEqual(bool(self.why), not runs, text)
        done = ['check', 'apply stock yes', 'sysreboot']
        self.assertEqual(self.run_stick(True, 3), done)
        for text in ('hard disk: there', 'check: 3', 'apply stock: 0', 'restarting'):
            self.assertIn(text, self.log)
        self.assertEqual(self.run_stick(True, 3, apply=3), ['check', 'apply stock yes'])
        self.assertIn('apply stock: 3', self.log)
        self.assertEqual(self.run_stick(True, 3, pull=True), done)                  # the log cannot be written any more
        # BMW's own programming has begun: exactly the first 4 bytes of the FPGA sector are 0
        self.assertEqual(self.run_stick(True, 3, fpga=bytes(4) + FPGA[4:]), ['check'])
        self.assertIn('Nothing was written', self.log)
        for fpga in (b'\xff' * 0x40000, bytes(5) + FPGA[5:], bytes(3) + FPGA[3:], bytes(4) + FPGA[4:-1] + b'x', b'\xff' * 4 + FPGA[4:],
                     FPGA[:9] + b'\xff' * (0x40000 - 9), FPGA):
            self.assertEqual(self.run_stick(True, 3, fpga=fpga), done)
        for code in (0, 1, 4, 5):                                                   # not in recovery mode, or not known: hands off
            self.assertEqual(self.run_stick(True, code), ['check'])
            self.assertIn(f'check: {code}', self.log)


if __name__ == '__main__':
    unittest.main()
