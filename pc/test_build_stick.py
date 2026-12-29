"""Test for build_stick.py and car/stick/stick.sh with made-up files. No BMW data needed.

    python -m unittest -v test_build_stick      (the script part needs Linux/WSL and mksh: PATH or $KSH_BIN)
"""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import build_stick

KSH = os.environ.get('KSH_BIN') or shutil.which('mksh')
FPGA = (b'.HDG' + bytes(range(1, 253)) * 1041)[:0x40000]
PROGRAM = b'\x7fELF\x01\x01' + bytes(12) + b'\x2a\x00'


class Stick(unittest.TestCase):
    def setUp(self):
        self.t = t = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, t)
        for name in ('stock', 'nbt'):
            (t / 'packs' / name).mkdir(parents=True)
            (t / 'packs' / name / 'manifest.txt').write_text('format=1\n')
        (t / 'packs/unit').mkdir()
        (t / 'menu').mkdir()
        for name in ('menu', 'restart'):
            (t / 'menu' / name).write_bytes(PROGRAM)

    def build(self):
        return build_stick.build(self.t / 'packs', self.t / 'menu', self.t / 'out')

    def test_tree(self):
        self.assertEqual(self.build(), ['nbt', 'stock'])
        files = {p.relative_to(self.t / 'out').as_posix() for p in (self.t / 'out').rglob('*') if p.is_file()}
        self.assertEqual(files, {'copie_scr.sh', 'packs/nbt/manifest.txt', 'packs/stock/manifest.txt',
                                 *(f'BOOTSCREEN/{n}' for n in ('menu', 'restart', 'run.sh', 'flash.sh', 'LICENSE.txt', 'NOTICE.txt'))})
        encoded = (self.t / 'out/copie_scr.sh').read_bytes()
        self.assertEqual(encoded[:11].hex(), 'c05e6668a1604fd5a417bf')                             # fixed: what the unit's launcher decodes
        script = build_stick.transform(encoded)
        self.assertTrue(script.startswith(b'#!/bin/ksh\n') and script.endswith(b'\nmain "$@"\n') and b'\r' not in script)

    def test_refuses(self):
        (self.t / 'menu/restart').write_bytes(b'\x7fELF\x02')
        with self.assertRaises(SystemExit):
            self.build()
        (self.t / 'menu/restart').unlink()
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

    def run_stick(self, recovery, check=0, apply=0, files=None, pull=False, fpga=None, menu='exit 0', argument=True, broken=False):
        """the finished script with its paths moved into the temporary folder; what it called"""
        t = self.t
        shutil.rmtree(t / 'out', ignore_errors=True)
        self.build()
        self.root = root = t / 'root'
        shutil.rmtree(root, ignore_errors=True)
        for folder in ('usr/HBproject', 'mnt/hbuser/bootscreen', 'dev/shmem', 'fs'):
            (root / folder).mkdir(parents=True)
        self.stick = stick = root / 'mnt/umass00100t12'
        (t / 'out').rename(stick)
        (stick / 'BOOTSCREEN/flash.sh').write_text(
            'echo "$2 $3 $4 ${BOOT_DEV:-}" >> "$T/calls"; [ $2 = check ] || exit %d\n%s\nexit %d\n'
            % (apply, f'mv {stick} {t}/pulled' if pull else '', check))
        (stick / 'BOOTSCREEN/restart').write_text(f'#!{KSH}\necho restart >> "$T/calls"\n')
        (stick / 'BOOTSCREEN/menu').write_text(f'#!{KSH}\nR={root}\necho "menu $1" >> "$T/calls"\n[ "$1" = restore ] && exit\n{menu}\n')
        if recovery:
            (root / 'usr/HBproject/Bootloader').touch()
        for name, text in (files or {}).items():
            (root / name).write_text(text)
        if fpga is not None:                                                        # the start of the flash, and of the backup
            (stick / 'packs/unit/fs0p0-head.bin').write_bytes(b'p' * 0x40000)
            (stick / 'packs/stock/fpga.bin').write_bytes(FPGA)
            (root / 'dev/fs0').write_bytes(b'p' * 0x40000 + fpga + b'behind it')
        script = build_stick.transform((stick / 'copie_scr.sh').read_bytes()).decode()
        for path in ('/usr/HBproject/', '/fs/usb', '/mnt/umass', '/mnt/hbuser', '/dev/shmem/', '/dev/fs0'):
            self.assertIn(path, script)
            script = script.replace(path, f'{root}{path}')
        script = script.replace('PATH=/bin:', f'PATH={t}/bin:/bin:')
        (t / 'bin').mkdir(exist_ok=True)
        (t / 'bin/cp').unlink(missing_ok=True)
        if not (t / 'bin/ksh').exists():
            (t / 'bin/ksh').symlink_to(KSH)
            (t / 'bin/sleep').symlink_to('/bin/true')
        if broken:                                                                  # a stick that is read wrongly
            (t / 'bin/cp').write_text('#!/bin/sh\nhead -c 9 "$1" > "$2"\n')
            (t / 'bin/cp').chmod(0o755)
        (t / 'script').write_text(script)
        (t / 'calls').write_text('')
        subprocess.run([KSH, t / 'script'] + [stick] * argument, timeout=60,
                       env={'T': str(t), 'PATH': f'{t}/bin:/usr/bin:/bin', 'BOOT_DEV': 'bad'})
        log = stick / 'recovery.txt'
        self.log = log.read_text() if log.exists() else ''
        shutil.rmtree(t / 'pulled', ignore_errors=True)
        return [line.strip() for line in (t / 'calls').read_text().splitlines()]

    @unittest.skipUnless(KSH, 'needs mksh')
    def test_recovery(self):
        done = ['check', 'apply stock yes', 'restart']
        self.assertEqual(self.run_stick(True, 3), done)
        for text in ('hard disk: there', 'check: 3', 'apply stock: 0', 'restarting'):
            self.assertIn(text, self.log)
        self.assertFalse((self.root / 'dev/shmem/bootscreen.script').exists())
        self.assertEqual(self.run_stick(True, 3, argument=False), done)
        self.assertEqual(self.run_stick(True, 3, apply=3), ['check', 'apply stock yes'])
        self.assertIn('apply stock: 3', self.log)
        self.assertEqual(self.run_stick(True, 3, pull=True), done)                  # the log cannot be written any more
        # BMW's own programming has begun: exactly the first 4 bytes of the FPGA sector are 0
        self.assertEqual(self.run_stick(True, 3, fpga=bytes(4) + FPGA[4:]), ['check'])
        self.assertIn('Nothing was written', self.log)
        for fpga in (b'\xff' * 0x40000, bytes(5) + FPGA[5:], bytes(3) + FPGA[3:], bytes(4) + FPGA[4:-1] + b'x', b'\xff' * 4 + FPGA[4:],
                     FPGA[:9] + b'\xff' * (0x40000 - 9), FPGA):
            self.assertEqual(self.run_stick(True, 3, fpga=fpga), done)
        for code in (0, 1, 2, 4, 5, 127):                                           # not in recovery mode, or not known: hands off
            self.assertEqual(self.run_stick(True, code), ['check'])
            self.assertIn(f'check: {code}', self.log)
        self.assertEqual(self.run_stick(True, 3, broken=True), [])
        self.assertIn('Nothing was done', self.log)

    @unittest.skipUnless(KSH, 'needs mksh')
    def test_menu(self):
        one = ['menu', 'menu restore']
        self.assertEqual(self.run_stick(False), ['menu restore', *one])             # and no flasher
        self.assertEqual((self.root / 'dev/shmem/bootscreen.stick').read_text(), f'{self.stick}\n')
        for bad in ('exit 2', 'exit 3', 'kill -9 $$'):
            self.assertEqual(self.run_stick(False, menu=bad), ['menu restore', *one * 3])       # shown again, not for ever
        self.assertEqual(self.run_stick(False, broken=True), [])
        # restart: only when the menu asks for it and the last run says that it is safe
        state, ask = 'dev/shmem/bootscreen.state', 'exit 10'
        for text, ok in (('RUN 5 apply x\nBEFORE 0\nOK\nEND 0\n', 1), ('RUN 5 arm stock\nBEFORE 0\nEND 3\n', 1), ('', 0),
                         ('RUN 5 apply x\nBEFORE 0\n', 0), ('RUN 5 apply x\nBEFORE 0\nEND 0\nmore\n', 0), ('RUN 5 arm stock\nEND 4\n', 0),
                         *((f'RUN 5 apply x\nBEFORE 0\nEND {n}\n', 0) for n in (1, 2, 3, 4, 5, 137, ''))):
            calls = self.run_stick(False, menu=ask, files={state: text})
            self.assertEqual(calls, ['menu restore', *(one + ['restart'] * ok) * 3], text)          # the fake restart comes back
        good = {state: 'RUN 5 apply x\nBEFORE 0\nEND 0\n'}
        for more in ('dev/shmem/bootscreen.lock', 'mnt/hbuser/bootscreen/writing'):
            self.assertNotIn('restart', self.run_stick(False, menu=ask, files={**good, more: ''}))
        self.assertNotIn('restart', self.run_stick(False, menu=ask))                # no run at all
        self.assertNotIn('restart', self.run_stick(False, files=good))              # not asked for

    @unittest.skipUnless(KSH, 'needs mksh')
    def test_inserted_twice(self):
        """the launcher starts the script again while it runs: the second one only says where the stick is"""
        calls = self.run_stick(False, menu='rm $R/dev/shmem/bootscreen.stick; ksh $T/script $R/mnt/umass*; '
                                           '[ -s $R/dev/shmem/bootscreen.stick ] && echo told >> $T/calls; exit 0')
        self.assertEqual(calls, ['menu restore', 'menu', 'told', 'menu restore'])


if __name__ == '__main__':
    unittest.main()
