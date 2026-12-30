"""Tests for flash.sh against a fake 128 MiB flash file. Never touches a device. No BMW data.

    python3 -m unittest -v test_flash      (Linux/WSL; needs mksh, the closest thing to the pdksh of QNX: PATH or $KSH_BIN)

The fake tools (this file, called as cat/cp/cmp/flashit) behave like the unit's: see docs/flasher.md for the evidence.
"""
import io
import os
import random
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest

K, S = 1 << 10, 1 << 18
HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------- fake tools
def die_now():
    os.killpg(0, signal.SIGKILL)                        # power off: script, pipe partners and this process


def event(kind):
    """count this call; return the fault to inject: FAULT = "KIND:FIRST[-LAST]:WHAT[,...]", KIND 'any' counts every tool"""
    faults = os.environ.get('FAULT', '').split(',')
    hit = None
    for name in (kind, 'any'):
        path = os.path.join(os.environ['CALLS'], name)
        with open(path, 'ab') as f:
            f.write(b'.')
            f.flush()
            n = f.tell()      # the end of this call's own dot: two tools of a pipe never get the same number
        for fault in filter(None, faults):
            k, span, what = fault.split(':')
            a, _, b = span.partition('-')
            if k == name and int(a) <= n <= int(b or a):
                hit = what
    if hit == 'off':
        die_now()
    return hit


def fake_flashit(args):
    dev, addr, erase, file, d = None, 0, 0, None, False
    while args:
        o = args.pop(0)
        if o == '-d': d = True
        elif o == '-p': dev = args.pop(0)
        elif o == '-a': addr = int(args.pop(0), 16)
        elif o == '-e': erase = int(args.pop(0), 16)
        elif o == '-f': file = args.pop(0)
        else: sys.exit('unknown option')
    data = open(file, 'rb').read() if file else b''
    size = len(data) if file else erase
    if addr + size > os.path.getsize(dev):
        sys.exit('address+size larger than total flash size')
    with open(dev, 'r+b', buffering=0) as f:
        if d or not file:
            for a in range(addr // S * S, addr + size, S):      # whole sectors, one after the other
                what = event('erase')
                if what == 'error': sys.exit('DCMD_F3S_ERASE failed')
                f.seek(a)
                if what in ('half', 'part'):                    # an erase that was cut off leaves anything
                    f.write(random.Random(a).randbytes(S // 2))
                    if what == 'half': die_now()
                    sys.exit('DCMD_F3S_ERASE failed')
                f.write(b'\xff' * S)
        for i in range(0, len(data), S // 2):
            what = event('write')
            block = data[i:i + S // 2]
            f.seek(addr + i)
            old = f.read(len(block))
            new = (int.from_bytes(old, 'big') & int.from_bytes(block, 'big')).to_bytes(len(block), 'big')   # NOR: only clears bits
            if what == 'error': sys.exit("can't write")
            if what in ('half', 'part'): new = new[:len(new) // 2] + old[len(new) // 2:]
            if what == 'bit': new = new[:9999] + bytes([new[9999] ^ 4]) + new[10000:]                       # and no error message
            f.seek(addr + i)
            f.write(new)
            if what == 'flip':                                          # a bit of the picture goes bad at the same time
                f.seek(0x6a0000)
                b = f.read(1)[0]
                f.seek(0x6a0000)
                f.write(bytes([b ^ 1]))
            if what == 'half': die_now()
            if what == 'part': sys.exit("can't write")
        if file and open(file, 'rb').read() != open(dev, 'rb').read()[addr:addr + size]:
            sys.exit('FAILED!!!')


def fake_cmp(args):
    event('cmp')
    every = args[0] == '-l'
    names = args[1:] if every else args
    try:
        a, b = (sys.stdin.buffer if n == '-' else open(n, 'rb') for n in names)
    except OSError as e:
        print("cmp: Can't open file '%s' for read" % e.filename, file=sys.stderr)
        sys.exit(2)
    if every and names[1] == os.environ['BOOT_DEV'] and event('cmpdev') == 'eof':       # read error: cmp takes it as the end
        b = io.BytesIO(b.read(0x80000))
    pos, line, rc = 0, 1, 0
    while True:
        x, y = a.read(1 << 20), b.read(1 << 20)
        n = min(len(x), len(y))
        if x[:n] != y[:n]:
            rc = 1
            for i in range(n):
                if x[i] != y[i]:
                    if not every:
                        print('%s %s differ: char %d, line %d' % (*names, pos + i + 1, line + x[:i].count(b'\n')))
                        sys.exit(1)
                    print('%d %o %o' % (pos + i + 1, x[i], y[i]))
        if len(x) != len(y):
            print('cmp: EOF on ' + names[len(x) > len(y)], file=sys.stderr)
            sys.exit(2 if rc else 1)
        if not x:
            sys.exit(rc)
        pos, line = pos + n, line + x.count(b'\n')


def fake_cp(args):
    what = event('cp')
    data = open(args[0], 'rb').read()
    with open(args[1], 'wb') as f:
        f.write(data[:len(data) // 2] if what == 'full' else data)
    if what == 'full':
        sys.exit('cp: No space left on device')


def fake_cat(args):
    event('cat')
    out = sys.stdout.buffer
    try:
        for n in args:
            with open(n, 'rb') as f:
                shutil.copyfileobj(f, out, 1 << 20)
        out.flush()
    except BrokenPipeError:
        os._exit(1)


# ---------------------------------------------------------------- test data
def build_unit(r):
    """a flash image with random content where the flasher looks; returns (image, stock, fpga)"""
    img = bytearray(b'\xff' * (128 << 20))
    img[0:0x1c0000] = r.randbytes(0x1c0000)
    img[0x40000:0x40004] = b'.HDG'
    img[0x100000:0x1c0000] = img[0x40000:0x100000]
    img[0x1c0000:0x740000] = r.randbytes(0x740000 - 0x1c0000)
    img[0x740000:0x740007] = b'imagefs'
    img[0x6dc0000:0x7200000] = r.randbytes(0x440000)
    return img


def put(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as f:
        f.write(data)


def pack(root, name, img, patched):
    put(root + '/%s/original.bin' % name, img[0x680000:0x740000])
    put(root + '/%s/patched.bin' % name, patched)
    put(root + '/%s/patched.chk' % name, patched)
    put(root + '/%s/fpga.bin' % name, img[0x40000:0x80000])
    put(root + '/%s/fpga-notag.bin' % name, b'\xff' * 4 + img[0x40004:0x80000])
    put(root + '/%s/manifest.txt' % name, ('format=1\nname=%s\noriginal_sha256=0\n' % name).encode())


KSH = os.environ.get('KSH_BIN') or shutil.which('mksh') or shutil.which('ksh')


@unittest.skipUnless(KSH and os.name == 'posix', 'needs Linux and mksh')
class Flash(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.top = tempfile.mkdtemp(prefix='bootflash')
        cls.addClassCleanup(shutil.rmtree, cls.top)
        r = random.Random(1)
        cls.img = img = build_unit(r)
        cls.pic = {'stock': bytes(img[0x680000:0x740000]), 'one': r.randbytes(0xc0000), 'two': r.randbytes(0xc0000)}
        cls.packs0 = cls.top + '/packs0'
        for name, data in cls.pic.items():
            pack(cls.packs0, name, img, data)
        put(cls.packs0 + '/unit/fs0p0-head.bin', img[0:0x40000])
        put(cls.packs0 + '/unit/fs0p0-tail.bin', img[0x80000:0x1c0000])
        put(cls.packs0 + '/unit/fs0p2-head.bin', img[0x280000:0x680000])
        put(cls.packs0 + '/unit/fs0p4.bin', img[0x6d80000:0x72c0000])
        cls.tools = cls.top + '/tools'
        os.mkdir(cls.tools)
        for t in ('cat', 'cp', 'cmp', 'flashit'):
            with open(cls.tools + '/' + t, 'w') as f:
                f.write('#!/bin/sh\nexec %s -IS %s %s "$@"\n' % (shlex.quote(sys.executable), shlex.quote(os.path.abspath(__file__)), t))
            os.chmod(f.name, 0o755)

    def setUp(self):
        self.dir = tempfile.mkdtemp(dir=self.top)
        self.addCleanup(shutil.rmtree, self.dir)
        self.dev = self.dir + '/fs0'
        self.packs = self.dir + '/stick'
        shutil.copytree(self.packs0, self.packs)
        self.reset()

    def reset(self, splash='stock', new_disk=True):
        if new_disk:
            shutil.rmtree(self.dir + '/hdd', ignore_errors=True)
        put(self.dev, self.img)
        put(self.dev + 'p1', self.img[0x1c0000:0x280000])
        put(self.dev + 'p4', self.img[0x6d80000:0x72c0000])
        self.poke(0x680000, self.pic[splash])
        self.kill_lock()

    def kill_lock(self):                                        # what a restart does
        for name in ('lock', 'lock.cmp', 'lock.cmp.ok'):
            if os.path.exists(self.dir + '/' + name):
                os.remove(self.dir + '/' + name)

    def poke(self, addr, data):
        with open(self.dev, 'r+b') as f:
            f.seek(addr)
            f.write(data)

    def flash(self):
        with open(self.dev, 'rb') as f:
            return f.read()

    def run_sh(self, *args, **kw):
        rc = self.run_sh_raw(*args, **kw)
        if rc in (0, 2):                                # a good FPGA sector: the mark "4 zero bytes are ours" must not be left over
            self.assertFalse(os.path.exists(self.dir + '/hdd/tagtest'), self.out)
        return rc

    def run_sh_raw(self, *args, fault=None):
        calls = tempfile.mkdtemp(dir=self.dir)
        env = {'PATH': '/bin', 'BOOT_DEV': self.dev, 'BOOT_WORK': self.dir + '/hdd', 'BOOT_LOCK': self.dir + '/lock',
               'BOOT_TOOLS': self.tools, 'CALLS': calls}
        if fault:
            env['FAULT'] = fault
        p = subprocess.run([KSH, HERE + '/flash.sh', self.packs, *args], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, start_new_session=True, timeout=300)
        self.out = p.stdout.decode()
        self.calls = {k: os.path.getsize(calls + '/' + k) for k in os.listdir(calls)}
        return p.returncode

    def starts(self):
        """what the IPL starts; the brick case fails the test. Also: nothing outside the allowed sectors has changed."""
        now, was = self.flash(), self.img
        for a, b in ((0, 0x40000), (0x80000, 0x680000), (0x740000, len(was))):
            self.assertTrue(now[a:b] == was[a:b], 'written outside the allowed sectors\n' + self.out)
        if now[0x40000:0x80000] != was[0x40000:0x80000]:
            return 'recovery'
        for name, data in self.pic.items():
            if now[0x680000:0x740000] == data:
                return name
        self.fail('BRICK: normal start with a broken picture\n' + self.out)

    # ------------------------------------------------------------ normal use
    def test_apply_other_restore(self):
        self.assertEqual(self.run_sh('check'), 0, self.out)
        self.assertIn('Picture: stock', self.out)
        self.assertEqual(self.run_sh('apply', 'one', 'yes'), 0, self.out)
        self.assertEqual(self.starts(), 'one')
        self.assertEqual(self.run_sh('check'), 0, self.out)
        self.assertIn('Picture: one', self.out)
        self.assertEqual(self.run_sh('apply', 'two', 'yes'), 0, self.out)
        self.assertEqual(self.starts(), 'two')
        self.assertEqual(self.run_sh('apply', 'two', 'yes'), 0, self.out)
        self.assertNotIn('erase', self.calls)                   # already there
        self.assertEqual(self.run_sh('apply', 'stock', 'yes'), 0, self.out)
        self.assertTrue(self.flash() == bytes(self.img))
        with open(self.packs + '/report.txt') as f:
            self.assertIn('OK: stock', f.read())

    def test_remembers_the_written_pack(self):
        """every pack tried reads the whole flash: the one written last is tried first, whatever its place in the alphabet"""
        reads = {}
        for name in ('one', 'two'):
            self.reset()
            self.assertEqual(self.run_sh('apply', name, 'yes'), 0, self.out)
            self.assertEqual(self.run_sh('check'), 0, self.out)
            reads[name] = self.calls['cmp']
        self.assertEqual(reads['two'], reads['one'])
        for bad in (b'one\n', b'gone\n', b'../one *\n', b'\0\xff', b''):          # stale or garbage: only costs time
            put(self.dir + '/hdd/active', bad)
            self.assertEqual(self.run_sh('check'), 0, self.out)
            self.assertIn('Picture: two', self.out)
        os.remove(self.dir + '/hdd/active')
        os.mkdir(self.dir + '/hdd/active')                                          # cannot be written
        self.assertEqual(self.run_sh('apply', 'one', 'yes'), 0, self.out)
        self.assertEqual(self.starts(), 'one')
        self.assertEqual(self.run_sh('check'), 0, self.out)
        self.assertIn('Picture: one', self.out)

    def test_recovery_test(self):
        self.assertEqual(self.run_sh('arm', 'yes'), 3, self.out)
        self.assertIn('LEFT IN RECOVERY MODE', self.out)
        self.assertEqual(self.starts(), 'recovery')
        self.assertNotIn('erase', self.calls)                  # only the 4 bytes of the tag, as BMW's programming does
        self.assertEqual(self.flash()[0x40000:0x80000], bytes(4) + bytes(self.img[0x40004:0x80000]))
        self.assertTrue(os.path.exists(self.dir + '/hdd/tagtest'))
        self.assertEqual(self.run_sh('check'), 3, self.out)
        self.assertEqual(self.run_sh('apply', 'stock', 'yes'), 0, self.out)
        self.assertEqual((self.calls['erase'], self.calls['write']), (5, 11))        # the whole sector first, the picture too
        self.assertTrue(self.flash() == bytes(self.img))
        self.assertFalse(os.path.exists(self.dir + '/hdd/tagtest'))

    def test_tag_repaired_by_the_recovery_system(self):
        self.assertEqual(self.run_sh('arm', 'yes'), 3, self.out)
        self.kill_lock()
        self.poke(0x40000, b'.HDG')
        self.assertEqual(self.run_sh('check'), 0, self.out)
        self.assertFalse(os.path.exists(self.dir + '/hdd/tagtest'))

    def test_end_of_recovery_test(self):
        """the FPGA sector only, whatever picture is in the flash; the RAM copy of cmp is there for the next run"""
        for name in ('stock', 'one'):
            with self.subTest(name=name):
                self.reset(name)
                self.assertEqual(self.run_sh('arm', 'yes'), 3, self.out)
                self.assertTrue(os.path.exists(self.dir + '/lock.cmp'))
                self.assertEqual(self.run_sh('untest', 'yes'), 0, self.out)
                self.assertEqual((self.calls['erase'], self.calls['write']), (1, 4))       # tag cleared, sector, tag
                self.assertEqual(self.starts(), name)
                self.assertEqual(self.run_sh('untest', 'yes'), 0, self.out)
                self.assertNotIn('write', self.calls)
        self.run_sh('apply', 'two', 'yes', fault='erase:3:half')                    # picture half written: not for untest
        self.kill_lock()
        before = self.flash()
        self.assertEqual(self.run_sh('untest', 'yes'), 3, self.out)
        self.assertTrue(self.flash() == before)

    def test_tag_cannot_be_cleared(self):
        for fault in ('write:1:error', 'write:1:part'):
            with self.subTest(fault=fault):
                self.reset('one')
                self.assertEqual(self.run_sh('arm', 'yes', fault=fault), 2, self.out)
                self.assertEqual(self.starts(), 'one')

    def test_power_off_while_clearing_the_tag(self):
        self.run_sh('arm', 'yes', fault='write:1:half')
        self.kill_lock()
        self.assertEqual(self.starts(), 'recovery')
        self.assertEqual(self.run_sh('apply', 'stock', 'yes'), 0, self.out)
        self.assertTrue(self.flash() == bytes(self.img))

    # ------------------------------------------------------------ refusals: the flash is never written
    def refused(self, *args, fault=None, text='REFUSED', rc=5):
        """rc 1: known that the unit starts normally, 3: recovery mode, 4: broken picture, 5: not known"""
        before = self.flash()
        self.assertEqual(self.run_sh(*args, fault=fault), rc, self.out)
        self.assertEqual('The unit starts normally.' in self.out, rc == 1, self.out)
        self.assertEqual('LEFT IN RECOVERY MODE' in self.out, rc == 3, self.out)
        self.assertEqual('RECOVERY MODE IS OFF' in self.out, rc == 4, self.out)
        self.assertIn(text, self.out)
        self.assertNotIn('erase', self.calls)
        self.assertNotIn('write', self.calls)
        self.assertTrue(self.flash() == before)

    def test_needs_confirmation_and_name(self):
        self.refused('apply', 'one', text='not confirmed')
        self.refused('arm', text='not confirmed')
        self.refused('apply', '../one', 'yes', text='bad pack name')
        self.refused('apply', 'unit', 'yes', text='bad pack name')
        self.refused('apply', 'none', 'yes', text='not a complete pack', rc=1)
        self.refused(text='usage')

    def test_wrong_unit(self):
        for addr in (0x10, 0x3ffff, 0x40000, 0x41234, 0x7ffff, 0x80000, 0x100000, 0x280000, 0x67ffff, 0x680000, 0x73ffff):
            with self.subTest(hex(addr)):
                self.reset()
                self.poke(addr, bytes([self.img[addr] ^ 1]))
                if 0x40000 <= addr < 0x80000:                   # looks like an FPGA sector that was cut off; must end good
                    self.assertEqual(self.run_sh('apply', 'one', 'yes'), 0, self.out)
                    self.assertEqual(self.starts(), 'one')
                else:
                    self.refused('apply', 'one', 'yes')
        # another FPGA version: the sector and the rest of the image differ
        self.reset()
        self.poke(0x50000, bytes(0x40000))
        self.refused('apply', 'one', 'yes', text='not the one')

    def test_wrong_recovery_system(self):
        with open(self.dev + 'p4', 'r+b') as f:
            f.seek(0x50000)
            f.write(b'xx')
        self.refused('apply', 'one', 'yes', text='recovery system', rc=1)

    def test_shifted_partitions(self):
        put(self.dev + 'p1', self.img[0x1c0000:0x240000])
        self.refused('apply', 'one', 'yes')

    def test_bad_packs(self):
        def cut(p): put(p, open(p, 'rb').read()[:-1])
        def longer(p): put(p, open(p, 'rb').read() + b'\xff' * S)
        def flip(p): b = bytearray(open(p, 'rb').read()); b[len(b) // 2] ^= 1; put(p, b)
        cases = [(f, ['one/patched.bin']) for f in (cut, longer, flip, os.remove)]
        cases += [(f, ['one/patched.bin', 'one/patched.chk']) for f in (cut, longer)]
        cases += [(f, ['one/fpga.bin', 'stock/fpga.bin']) for f in (cut, longer)]
        cases += [(f, [n]) for f in (flip, cut, os.remove)
                  for n in ('one/patched.chk', 'one/fpga.bin', 'stock/fpga.bin', 'one/original.bin', 'stock/original.bin',
                            'stock/patched.chk', 'unit/fs0p0-head.bin', 'unit/fs0p0-tail.bin', 'unit/fs0p2-head.bin', 'unit/fs0p4.bin')]
        cases += [(os.remove, ['one/manifest.txt']), (os.remove, ['stock/manifest.txt']),
                  (lambda p: put(p, b'format=2\nname=one\n'), ['one/manifest.txt'])]
        for change, names in cases:
            with self.subTest(change=change.__name__, names=names):
                for n in names:
                    change(self.packs + '/' + n)
                self.refused('apply', 'one', 'yes', rc=1 if all(n[:3] == 'one' or n[-6:] == 'p4.bin' and change != os.remove for n in names) else 5)
                for n in names:
                    shutil.copy(self.packs0 + '/' + n, self.packs + '/' + n)

    def test_damaged_fpga_file(self):
        """must not look like a broken FPGA sector, which would then be 'repaired' with the damaged file"""
        self.flip_file(self.packs + '/stock/fpga.bin')
        for args in (['check'], ['arm', 'yes'], ['apply', 'stock', 'yes'], ['apply', 'one', 'yes']):
            self.refused(*args, text='same FPGA sector')
        shutil.rmtree(self.packs + '/one')
        shutil.rmtree(self.packs + '/two')
        self.refused('apply', 'stock', 'yes', text='same FPGA sector')

    def test_unknown_picture(self):
        self.poke(0x690000, b'something else')
        self.refused('apply', 'one', 'yes', text='unknown')

    def test_no_space(self):
        for n in [*range(1, 9), *range(10, 37)]:                # 18 originals from the stick, 4 of the pack, 10 saved, 4 next
            with self.subTest(n):
                self.reset()
                self.refused('apply', 'one', 'yes', fault='cp:%d:full' % n, rc=1 if n > 18 else 5)
        for n in (9, 37):                                       # second copy of the FPGA sector: another pack is tried. 37: the report
            self.reset()
            self.assertEqual(self.run_sh('apply', 'one', 'yes', fault='cp:%d:full' % n), 0, self.out)

    def test_already_running(self):
        put(self.dir + '/lock', b'')
        self.refused('apply', 'one', 'yes', text='already running')
        self.assertIn('delete %s/lock' % self.dir, self.out)
        self.assertNotIn('restart the unit first', self.out)

    # ------------------------------------------------------------ failures while writing
    def test_power_off_everywhere(self):
        """the power goes at every single tool call and in the middle of every erase and write; then the command is run again"""
        for start, target in (('stock', 'one'), ('one', 'stock'), ('one', 'two')):
            new_disk = target != 'two'                          # the last one with the originals saved by an earlier run
            if not new_disk:
                self.run_sh('apply', 'one', 'yes')
            def again():                                        # the same disk every time, or the numbers of the tool calls shift
                self.reset(start, new_disk)
                if not new_disk:
                    put(self.dir + '/hdd/active', b'one\n')     # the name written last
            again()
            self.assertEqual(self.run_sh('apply', target, 'yes'), 0, self.out)
            full = dict(self.calls)
            faults = ['%s:%d:%s' % (k, n, w) for k, w in (('any', 'off'), ('erase', 'half'), ('write', 'half'))
                      for n in range(1, full[k] + 1)]
            seen = set()
            for fault in faults:
                with self.subTest(start=start, target=target, fault=fault):
                    again()
                    self.assertEqual(self.run_sh('apply', target, 'yes', fault=fault), -signal.SIGKILL, self.out)
                    seen.add(self.starts())
                    self.kill_lock()
                    self.assertEqual(self.run_sh('apply', target, 'yes'), 0, self.out)
                    self.assertEqual(self.starts(), target)
            self.assertEqual(seen, {start, 'recovery', target})

    def test_power_off_twice(self):
        for first in ('erase:1:half', 'erase:3:half', 'write:7:half', 'write:8:half'):
            for second in ('erase:1:half', 'erase:2:half', 'write:1:half', 'write:2:half'):
                with self.subTest(first=first, second=second):
                    self.reset()
                    self.run_sh('apply', 'one', 'yes', fault=first)
                    self.kill_lock()
                    self.run_sh('apply', 'one', 'yes', fault=second)
                    self.assertEqual(self.starts(), 'recovery')
                    self.kill_lock()
                    self.assertEqual(self.run_sh('apply', 'stock', 'yes'), 0, self.out)
                    self.assertTrue(self.flash() == bytes(self.img))

    def test_errors_everywhere(self):
        """flashit fails once, or from some point on for ever, with and without an error message"""
        for kind, count, whats in (('erase', 5, ('error', 'part')), ('write', 8, ('error', 'part', 'bit'))):
            for n in range(1, count + 1):
                for what in whats:
                    with self.subTest(kind=kind, n=n, what=what):
                        self.reset()
                        self.assertEqual(self.run_sh('apply', 'one', 'yes', fault='%s:%d:%s' % (kind, n, what)), 0, self.out)
                        self.assertEqual(self.starts(), 'one')
                        self.reset()
                        rc = self.run_sh('apply', 'one', 'yes', fault='%s:%d-9999:%s' % (kind, n, what))
                        self.assertIn(rc, (2, 3), self.out)
                        self.assertEqual(self.starts() == 'recovery', rc == 3, self.out)
                        self.assertEqual('LEFT IN RECOVERY MODE' in self.out, rc == 3, self.out)
                        if rc == 2:
                            self.assertEqual(self.starts(), 'stock')
                        self.assertEqual(self.run_sh('apply', 'one', 'yes'), 0, self.out)
                        self.assertEqual(self.starts(), 'one')

    def test_new_picture_fails_original_comes_back(self):
        self.reset('two')
        self.assertEqual(self.run_sh('apply', 'one', 'yes', fault='write:1-18:bit'), 2, self.out)      # all three tries
        self.assertEqual(self.starts(), 'stock')
        self.assertIn('starts normally', self.out)

    def test_picture_breaks_at_the_end(self):
        """the last comparison finds the FPGA sector good and the picture broken"""
        # writes: 1 tag cleared, 2-7 picture, 8 tag cleared, 9-10 sector without tag, 11 tag. 12-14: the next three clears
        flip = 'write:11:flip'
        dead = ',write:12-14:error'                             # the tag cannot be cleared either: it stays good
        with self.subTest('FPGA sector cannot be erased, its tag can be cleared: left in recovery mode'):
            self.assertEqual(self.run_sh('apply', 'one', 'yes', fault=flip + ',erase:6-9999:error'), 3, self.out)
            self.assertEqual(self.starts(), 'recovery')
            self.assertEqual(self.run_sh('apply', 'one', 'yes'), 0, self.out)
            self.assertEqual(self.starts(), 'one')
        self.reset()
        with self.subTest('erase works: recovery mode again'):
            self.assertEqual(self.run_sh('apply', 'one', 'yes', fault=flip), 3, self.out)
            self.assertEqual(self.starts(), 'recovery')
            self.assertEqual(self.run_sh('apply', 'one', 'yes'), 0, self.out)
            self.assertEqual(self.starts(), 'one')
        with self.subTest('FPGA sector cannot be erased: stock written without recovery mode'):
            self.reset()
            self.assertEqual(self.run_sh('apply', 'one', 'yes', fault=flip + ',erase:6-8:error' + dead), 2, self.out)
            self.assertEqual(self.starts(), 'stock')
            self.assertNotIn('LEFT IN', self.out)
        with self.subTest('nothing can be erased'):
            first = ',write:1-3:error'                          # the three tag clears of the next run
            for again, fault, rc, picture in (('stock', None, 0, 'stock'), ('one', None, 0, 'one'),
                                              ('stock', 'erase:1-3:error' + first, 0, 'stock'), ('one', 'erase:1-3:error' + first, 2, 'stock')):
                self.reset()
                self.assertEqual(self.run_sh('apply', 'one', 'yes', fault=flip + ',erase:6-9999:error' + dead), 4, self.out)
                self.assertIn('DO NOT SWITCH OFF', self.out)
                self.assertNotIn('LEFT IN', self.out)
                self.refused('check', text='BROKEN', rc=4)
                self.refused('apply', 'none', 'yes', rc=4)
                self.assertEqual(self.run_sh('apply', again, 'yes', fault=fault), rc, self.out)
                self.assertEqual(self.starts(), picture)
                self.assertFalse(os.path.exists(self.dir + '/hdd/writing'))
        self.poke(0x690000, b'something else')                  # nothing unfinished any more: not our half written picture
        self.refused('apply', 'one', 'yes', text='unknown')

    def test_partial_other_recovery_system(self):
        """armed, the recovery system differs, power off while the FPGA sector is written: there must be a way to finish"""
        for damaged in (False, True):
            with self.subTest(damaged=damaged):
                self.reset('one')
                self.poke(0x40000, b'\xff' * S)           # as a picture write leaves it: erased
                with open(self.dev + 'p4', 'r+b') as f:
                    f.write(b'xx')
                self.run_sh('apply', 'stock', 'yes', fault='write:8:half')
                self.kill_lock()
                if damaged:                                     # must not be combined with a good FPGA sector
                    self.poke(0x6a0000, b'something else')
                    self.refused('apply', 'stock', 'yes', text='all packs', rc=3)
                else:
                    self.assertEqual(self.run_sh('apply', 'stock', 'yes'), 0, self.out)
                    self.assertTrue(self.flash()[:0x740000] == bytes(self.img[:0x740000]))

    def test_healthy_picture_is_not_broken(self):
        """the last comparison is cut off: the picture is complete. Its pack is gone or damaged, and nothing can be written"""
        self.assertEqual(self.run_sh('apply', 'one', 'yes'), 0, self.out)
        last_cmp = 'cmp:%d:off' % self.calls['cmp']
        for damage in ('gone', 'damaged', 'no stick'):
            for args in (['check'], ['arm', 'yes'], ['apply', 'stock', 'yes'], ['apply', 'two', 'yes']):
                with self.subTest(damage=damage, args=args):
                    self.reset()
                    self.run_sh('apply', 'one', 'yes', fault=last_cmp)
                    self.kill_lock()
                    self.assertTrue(os.path.exists(self.dir + '/hdd/writing'))
                    self.assertEqual(self.starts(), 'one')
                    if damage == 'gone':
                        shutil.rmtree(self.packs + '/one')
                    elif damage == 'damaged':
                        self.flip_file(self.packs + '/one/patched.bin')
                    else:
                        shutil.rmtree(self.packs)
                    rc = self.run_sh(*args, fault='erase:1-9999:error,write:1-9999:error')
                    self.assertEqual(rc, 0 if args == ['check'] else 1 if damage == 'no stick' and 'two' in args else 2, self.out)
                    self.assertEqual(self.starts(), 'one')
                    self.assertFalse(os.path.exists(self.dir + '/hdd/writing'))
                    self.assertEqual(self.run_sh('apply', 'stock', 'yes'), 0, self.out)
                    self.assertTrue(self.flash() == bytes(self.img))
                    shutil.rmtree(self.packs, ignore_errors=True)
                    shutil.copytree(self.packs0, self.packs)

    def test_old_picture_without_its_pack(self):
        """power off before the first erase of the next run: the picture in the flash is still known"""
        self.run_sh('apply', 'one', 'yes')
        shutil.rmtree(self.packs + '/one')
        self.run_sh('apply', 'two', 'yes', fault='write:1:off')
        self.kill_lock()
        self.assertEqual(self.starts(), 'one')
        self.assertEqual(self.run_sh('check'), 0, self.out)
        self.assertEqual(self.run_sh('apply', 'two', 'yes'), 0, self.out)

    def broken_picture(self):
        self.reset()
        self.assertEqual(self.run_sh('apply', 'one', 'yes', fault='write:11:flip,erase:6-9999:error,write:12-14:error'), 4, self.out)

    def test_not_surely_broken(self):
        """the copies of the picture written last are damaged: nobody knows if the one in the flash is complete"""
        self.broken_picture()
        self.flip_file(self.dir + '/hdd/next.chk')
        self.refused('check', text='BROKEN', rc=4)              # there is a second pair
        self.flip_file(self.dir + '/hdd/next2.bin')
        self.refused('apply', 'stock', 'yes', text='unknown')

    def test_arm_never_writes_the_picture(self):
        self.broken_picture()
        self.assertEqual(self.run_sh('arm', 'yes', fault='erase:1-3:error,write:1-3:error'), 4, self.out)
        self.assertEqual((self.calls['erase'], self.calls['write']), (3, 3))            # the three tag clears only
        self.assertEqual(self.run_sh('arm', 'yes'), 3, self.out)
        self.assertEqual(self.starts(), 'recovery')
        self.broken_picture()
        with open(self.dev + 'p4', 'r+b') as f:
            f.write(b'xx')
        self.refused('arm', 'yes', text='BROKEN', rc=4)
        self.assertEqual(self.run_sh('apply', 'one', 'yes'), 2, self.out)       # that recovery system is not started
        self.assertEqual(self.starts(), 'stock')

    def test_full_disk_with_broken_picture(self):
        self.broken_picture()
        for n in range(8, 12):
            self.refused('apply', 'one', 'yes', fault='cp:%d:full' % n, text='disk full', rc=4)
        self.refused('check', text='BROKEN', rc=4)
        self.assertEqual(self.run_sh('apply', 'stock', 'yes'), 0, self.out)
        self.assertTrue(self.flash() == bytes(self.img))

    def flip_file(self, path):
        with open(path, 'r+b') as f:
            f.seek(9999)
            b = f.read(1)[0]
            f.seek(9999)
            f.write(bytes([b ^ 1]))

    def test_saved_originals(self):
        """power off while writing; then the stick or the disk is bad. The originals saved by the first run are enough"""
        saved = self.dir + '/hdd/saved-stock.bin'
        names = ['stock/original.bin', 'stock/patched.chk', 'stock/fpga.bin', 'unit/fs0p0-head.bin', 'unit/fs0p4.bin']
        cases = [([n], None) for n in names] + [(names[:2], None), ([], 'cp:1-9999:full'), (['*'], None)]
        for damaged, fault in cases:
            with self.subTest(damaged=damaged, fault=fault):
                self.reset()
                self.run_sh('apply', 'one', 'yes', fault='erase:3:half')
                self.kill_lock()
                for n in damaged:
                    if n == '*':
                        shutil.rmtree(self.packs)
                    else:
                        self.flip_file(self.packs + '/' + n)
                self.refused('check', fault=fault, text='FPGA sector', rc=3)
                self.assertEqual(self.run_sh('apply', 'stock', 'yes', fault=fault), 0, self.out)
                self.assertTrue(self.flash() == bytes(self.img))
                with open(saved, 'rb') as f:
                    self.assertTrue(f.read() == self.pic['stock'])
                shutil.rmtree(self.packs, ignore_errors=True)
                shutil.copytree(self.packs0, self.packs)
        for n in ('stock.bin', 'fpga.chk', 'p0-tail', 'p4', 'blank'):       # the saved ones are bad, the stick is good
            with self.subTest(saved=n):
                self.run_sh('arm', 'yes')
                self.flip_file(self.dir + '/hdd/saved-' + n)
                self.assertEqual(self.run_sh('apply', 'stock', 'yes'), 0, self.out)
                self.assertTrue(self.flash() == bytes(self.img))
                self.flip_file(self.packs + '/stock/original.bin')          # and the good ones have been saved
                self.assertEqual(self.run_sh('check'), 0, self.out)
                self.flip_file(self.packs + '/stock/original.bin')

    def test_other_originals_on_stick(self):
        """both copies on the stick are changed in the same way, and the recovery system in the flash differs: the saved ones win"""
        self.run_sh('arm', 'yes')
        self.flip_file(self.packs + '/stock/original.bin')
        self.flip_file(self.packs + '/stock/patched.chk')
        with open(self.dev + 'p4', 'r+b') as f:
            f.write(b'xx')
        self.assertEqual(self.run_sh('apply', 'stock', 'yes'), 0, self.out)
        self.assertIn('WARNING', self.out)
        self.assertTrue(self.flash() == bytes(self.img))

    def test_refusal_in_recovery_mode(self):
        self.run_sh('arm', 'yes')
        self.refused('apply', 'none', 'yes', rc=3)
        self.refused('apply', 'one', 'yes', fault='cp:1-9999:full', rc=3)
        self.flip_file(self.packs + '/one/patched.bin')
        self.refused('apply', 'one', 'yes', rc=3)
        self.refused('apply', 'one', text='NOT KNOWN')
        shutil.rmtree(self.dir + '/hdd')
        self.flip_file(self.packs + '/stock/original.bin')
        self.refused('apply', 'stock', 'yes', text='NOT KNOWN')

    def test_partial(self):
        """FPGA sector half erased, and something else is wrong too"""
        self.run_sh('apply', 'one', 'yes', fault='erase:1:half')
        self.kill_lock()
        with open(self.dev + 'p4', 'r+b') as f:
            f.write(b'xx')
        self.refused('check', text='recovery system', rc=3)
        self.assertEqual(self.run_sh('apply', 'one', 'yes'), 2, self.out)       # the picture is not touched, only the FPGA sector
        self.assertEqual(self.starts(), 'stock')
        put(self.dev + 'p4', self.img[0x6d80000:0x72c0000])
        self.run_sh('apply', 'one', 'yes', fault='erase:1:half')
        self.kill_lock()
        self.poke(0x100000, bytes([self.img[0x100000] ^ 1]))    # not this unit, but the comparison ends before it
        self.refused('apply', 'one', 'yes', fault='cmpdev:1-99:eof', text='not the one')

    def test_marker_cannot_be_created(self):
        """nor the report: the FPGA sector is already empty then, so the script must go on"""
        for name in ('writing', 'report.txt'):
            for target in ('one', 'stock'):
                with self.subTest(name=name, target=target):
                    self.reset('two')
                    os.makedirs(self.dir + '/hdd/' + name)
                    self.assertEqual(self.run_sh('apply', target, 'yes'), 0, self.out)
                    self.assertEqual(self.starts(), target)

    def test_stick_pulled(self):
        """after the first erase nothing is needed from the stick"""
        with open(self.tools + '/flashit') as f:
            real = f.read()
        self.addCleanup(lambda: open(self.tools + '/flashit', 'w').write(real))
        with open(self.tools + '/flashit', 'w') as f:
            f.write(real.replace('exec', 'mv %s %s-gone 2>/dev/null\nexec' % (self.packs, self.packs)))
        self.assertEqual(self.run_sh('apply', 'one', 'yes'), 0, self.out)
        self.assertEqual(self.starts(), 'one')


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] in ('cat', 'cp', 'cmp', 'flashit'):
        globals()['fake_' + sys.argv[1]](sys.argv[2:])
    else:
        unittest.main()
