"""Power cuts and bad flash cells, followed by the real recovery path: stick.sh in "the recovery system". No BMW data.

    cd car && python3 -m unittest -v test_recovery       (Linux/WSL, mksh as for test_flash; about 10 minutes)

test_flash.py cuts the power and then runs flash.sh again by hand. Here the unit "boots": if the FPGA sector is not the original,
the stick's own script (stick.sh, paths moved into a temporary folder) has to bring the flash back to the original, alone.
Assumed, as the design does and nobody has tested: any damaged FPGA sector makes the IPL start the recovery system.
"""
import os
import random
import shlex
import shutil
import signal
import subprocess
import sys
import unittest

import test_flash as t

SECTORS = (0x40000, 0x680000, 0x6c0000, 0x700000)       # everything the flasher writes
KSH = t.KSH or 'mksh'                                   # without mksh or on Windows the inherited skip applies
SIGKILL = getattr(signal, 'SIGKILL', 9)


def fake_flashit(args):
    """NOR as in test_flash, plus: CUT="erase|write:N:BYTES:zero|rand", PROTECT="addr,..", STUCK="addr" (bit 0 reads back as 0)"""
    opt, d = {}, False
    while args:
        o = args.pop(0)
        if o == '-d':
            d = True
        else:
            opt[o] = args.pop(0)
    data = open(opt['-f'], 'rb').read() if '-f' in opt else b''
    addr, size = int(opt['-a'], 16), len(data) or int(opt['-e'], 16)
    cut = os.environ.get('CUT', '').split(':')
    protected = [int(a, 16) for a in os.environ.get('PROTECT', '').split(',') if a]
    stuck = int(os.environ.get('STUCK', '-1'), 16)

    def check_protected(a):                             # the driver asks the chip before it changes a sector
        if a // t.S * t.S in protected:
            sys.exit('Read-only file system')

    def cut_at(kind):
        """None, or (bytes done, shape) if the power goes during this operation"""
        path = os.path.join(os.environ['CALLS'], 'cut-' + kind)
        with open(path, 'ab') as f:
            f.write(b'.')
        if cut[0] == kind and os.path.getsize(path) == int(cut[1]):
            return int(cut[2]), cut[3]

    with open(opt['-p'], 'r+b', buffering=0) as f:
        def put(a, new):
            if a <= stuck < a + len(new):
                new = new[:stuck - a] + bytes([new[stuck - a] & 0xfe]) + new[stuck - a + 1:]
            f.seek(a)
            f.write(new)

        def get(a, n):
            f.seek(a)
            return f.read(n)

        if d or not data:
            for a in range(addr // t.S * t.S, addr + size, t.S):
                check_protected(a)
                c = cut_at('erase')
                if c:
                    n, shape = c
                    if shape == 'zero':                 # NOR erase first programs the whole sector to 0, from the start
                        put(a, bytes(n))
                    else:                               # then bits come up one by one: n bytes arbitrary, the rest still 0
                        r = random.Random(n)
                        put(a, r.randbytes(n) + bytes(t.S - n))
                    t.die_now()
                put(a, b'\xff' * t.S)
        if data:
            c = cut_at('write')
            end = c[0] if c else len(data)
            for i in range(0, end, t.S):
                check_protected(addr + i)
                block = data[i:min(i + t.S, end)]
                old = get(addr + i, len(block))
                put(addr + i, (int.from_bytes(old, 'big') & int.from_bytes(block, 'big')).to_bytes(len(block), 'big'))
            if c:
                t.die_now()
            if get(addr, len(data)) != data:
                sys.exit('FAILED!!!')


class Recovery(t.Flash):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with open(cls.tools + '/flashit', 'w') as f:
            f.write('#!/bin/sh\nexec %s -I -c %s "$@"\n' % (shlex.quote(sys.executable), shlex.quote(
                'import sys; sys.path.insert(0, %r); import test_recovery as r; r.fake_flashit(sys.argv[1:])' % t.HERE)))
        os.symlink(KSH, cls.tools + '/ksh')

    def reset(self, splash='stock', new_disk=True):
        super().reset(splash, new_disk)
        for n in os.listdir(self.dir):                  # RAM of the run before
            if n.startswith('ram-'):
                os.remove(self.dir + '/' + n)

    def env(self, **extra):
        calls = t.tempfile.mkdtemp(dir=self.dir)
        return {'PATH': '/bin', 'BOOT_DEV': self.dev, 'BOOT_WORK': self.dir + '/hbuser/bootscreen',
                'BOOT_LOCK': self.dir + '/ram-s.lock', 'BOOT_TOOLS': self.tools, 'CALLS': calls, **extra}

    def apply(self, name='one', **extra):
        return self.flasher('apply', name, 'yes', **extra)

    def flasher(self, *args, **extra):
        os.makedirs(self.dir + '/hbuser', exist_ok=True)
        p = subprocess.run([KSH, t.HERE + '/flash.sh', self.packs, *args], env=self.env(**extra), stdin=subprocess.DEVNULL,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True, timeout=300)
        self.out = p.stdout.decode()
        return p.returncode

    def power_off(self):                                # RAM is gone
        for n in os.listdir(self.dir):
            if n.startswith('ram-'):
                os.remove(self.dir + '/' + n)

    def recovery_stick(self, **extra):
        """insert the stick in the recovery system; True if its script restarts the unit"""
        usb = self.dir + '/usb'
        boot = usb + '/BOOTSCREEN'
        os.makedirs(boot, exist_ok=True)
        if not os.path.islink(usb + '/packs'):
            os.symlink(self.packs, usb + '/packs')
        shutil.copy(t.HERE + '/flash.sh', boot)
        t.put(boot + '/restart', b'#!/bin/sh\n: > "%s"\n' % (self.dir + '/restarted').encode())
        t.put(self.dir + '/Bootloader', b'')
        env = self.env(**extra)
        with open(t.HERE + '/stick/stick.sh') as f:
            script = f.read()
        q = shlex.quote
        # how the script knows the recovery system, whichever it uses
        marker = next(m for m in ('/usr/bin/boot_BL.sh', '/usr/HBproject/Bootloader') if '-f ' + m in script)
        script = script.replace('/bin/ksh ', KSH + ' ').replace('sleep 60', 'sleep 1').replace('sleep 30', 'sleep 0')
        for old, new in (('unset BOOT_DEV BOOT_WORK BOOT_LOCK BOOT_TOOLS',
                          'export ' + ' '.join('%s=%s' % (k, q(v)) for k, v in env.items() if k.startswith('BOOT_'))),
                         ('S=/dev/shmem/bootscreen', 'S=%s/ram-s' % self.dir), ('/mnt/hbuser', self.dir + '/hbuser'),
                         ('/dev/fs0', self.dev), (marker, self.dir + '/Bootloader'),
                         ('PATH=/bin:', 'PATH=%s:/bin:' % self.tools)):
            self.assertIn(old, script)
            script = script.replace(old, new)
        script = script.replace('/dev/shmem/', self.dir + '/ram-')       # a copy of itself in RAM, if it makes one
        t.put(self.dir + '/copie_scr.sh', script.encode())
        if os.path.exists(self.dir + '/restarted'):
            os.remove(self.dir + '/restarted')
        subprocess.run([KSH, self.dir + '/copie_scr.sh', usb], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                       stderr=subprocess.DEVNULL, start_new_session=True, timeout=300)
        return os.path.exists(self.dir + '/restarted')

    def log(self):
        with open(self.dir + '/usb/recovery.txt') as f:
            return f.read()

    def original(self):
        return self.flash() == bytes(self.img)

    def damaged_fpga(self):
        return self.flash()[0x40000:0x80000] != self.img[0x40000:0x80000]

    # ------------------------------------------------------------
    def test_cut_inside_every_operation(self):
        """apply: erase 1 = FPGA sector, 2-4 = picture, 5 = FPGA again; the writes are listed below"""
        erases = [(n, b, s) for n in range(1, 6) for b in (1, 3, 4, 5, t.S // 2, t.S - 1) for s in ('zero', 'rand')]
        # write 1 = tag cleared, 2 = picture, 3 = tag cleared again, 4 = FPGA sector without tag, 5 = tag
        writes = [(n, b) for n in (1, 3, 5) for b in range(5)] + [(2, b) for b in (0, 1, t.S, 2 * t.S + 1, 3 * t.S - 1)] + [
            (4, b) for b in (0, 1, 3, 4, 5, t.S // 2, t.S - 1)]
        refused, header_alone = [], []
        for cut in ['erase:%d:%d:%s' % c for c in erases] + ['write:%d:%d:-' % c for c in writes]:
            with self.subTest(cut=cut):
                self.reset()
                self.assertEqual(self.apply(CUT=cut), -SIGKILL, self.out)
                self.power_off()
                if not self.damaged_fpga():
                    self.assertIn(self.starts(), ('stock', 'one'))      # normal start: the picture must be complete
                    continue
                if self.flash()[0x40000:0x40004] == b'.HDG':            # safe only if the FPGA load of this sector fails
                    self.assertIn(self.starts(), ('recovery',))
                    header_alone.append(cut)
                    self.assertTrue(self.flash()[0x680000:0x740000] in self.pic.values(), 'header, damaged FPGA and picture')
                if self.recovery_stick():
                    self.assertTrue(self.original(), self.log())
                else:
                    refused.append(cut)
                    self.assertIn('E-Sys', self.log())
        # Also a cut that leaves exactly 4 zero bytes, which looks like BMW's programming: the mark tells the stick that they are ours.
        self.assertEqual(refused, [])
        # The tag is cleared before every erase and written last: never ".HDG" in front of a damaged FPGA image.
        self.assertEqual(header_alone, [])

    def test_recovery_test_never_writes_the_picture(self):
        """the stick goes in while the FPGA sector is being written back (half), or after a cut erase of it (empty)"""
        for name, how, data in (('half', 0x60000, b'\xff' * (t.S // 2)), ('empty', 0x40000, b'\xff' * t.S)):
            with self.subTest(name):
                self.reset('one')
                self.assertEqual(self.flasher('arm', 'yes'), 3, self.out)
                self.power_off()
                self.poke(how, data)
                self.assertTrue(self.recovery_stick(), self.log())
                self.assertEqual(self.starts(), 'one', self.log())

    def test_cut_again_during_recovery(self):
        for first in ('erase:3:131072:rand', 'write:2:131072:-'):
            for second in ('erase:1:1:zero', 'erase:3:131072:rand', 'write:1:262145:-', 'write:2:5:-'):
                with self.subTest(first=first, second=second):
                    self.reset()
                    self.apply(CUT=first)
                    self.power_off()
                    self.recovery_stick(CUT=second)
                    self.power_off()
                    if self.damaged_fpga():
                        self.assertTrue(self.recovery_stick(), self.log())
                        self.assertTrue(self.original(), self.log())
                    else:
                        self.assertIn(self.starts(), ('stock', 'one'))

    def test_hard_disk_lost(self):
        """the cut also took the files that were not on the disk yet: the stick alone is enough"""
        for cut in ('erase:1:131072:rand', 'erase:3:131072:rand', 'write:2:131072:-'):
            with self.subTest(cut):
                self.reset()
                self.apply(CUT=cut)
                self.power_off()
                shutil.rmtree(self.dir + '/hbuser/bootscreen')
                self.assertTrue(self.recovery_stick(), self.log())
                self.assertTrue(self.original())

    def test_write_protected_sector(self):
        """docs/flasher.md "Not proven": a protected picture sector ends with 2. Only true for the first of the three."""
        got = {}
        for a in SECTORS:
            with self.subTest(hex(a)):
                self.reset()
                code = self.apply(PROTECT=hex(a))
                got[a] = code, self.starts()
                if code == 3:                                           # can the recovery stick get out again?
                    self.power_off()
                    got[a] += (self.recovery_stick(PROTECT=hex(a)),)
        self.assertEqual(got, {0x40000: (2, 'stock'), 0x680000: (2, 'stock'),
                               0x6c0000: (3, 'recovery', False), 0x700000: (3, 'recovery', False)})

    def test_stuck_bit(self):
        """one worn cell in each written sector: never a normal start with a broken picture"""
        for a in SECTORS:
            with self.subTest(hex(a)):
                self.reset()
                want, base = (self.img, 0) if a == 0x40000 else (self.pic['one'], 0x680000)    # what gets written there
                bit = next(i for i in range(a + 100, a + t.S) if want[i - base] & 1)           # a byte that needs the bit
                code = self.apply(STUCK=hex(bit))
                self.assertIn(code, (2, 3), self.out)
                self.starts()


for _name in dir(t.Flash):
    if _name.startswith('test_') and _name not in vars(Recovery):
        setattr(Recovery, _name, None)                  # test_flash runs those

if __name__ == '__main__':
    unittest.main()
