"""Tests for the app: the real bootscreen.c and run.sh, with a fake CFW host and a fake flash.sh. No BMW data, no device.

    CFW=/path/to/cfw python3 -m unittest -v test_app      (Linux/WSL; needs gcc and mksh: PATH or $KSH_BIN)
"""
import ctypes as C
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
KSH = os.environ.get('KSH_BIN') or shutil.which('mksh')
CFW = os.environ.get('CFW', '')

# prints its arguments; what it does comes from the file "plan"
FLASH = '''echo "$*|${BOOT_DEV:-}${BOOT_WORK:-}${BOOT_LOCK:-}${BOOT_TOOLS:-}" >> "${0%/*}/calls"
. "${0%/*}/plan"
'''


class Notice(C.Structure):
    _fields_ = [('size', C.c_uint32), ('text', C.c_char_p), ('ms', C.c_uint32), ('style', C.c_uint32)]


P, V = C.c_void_p, C.CFUNCTYPE
REFRESH, TEXT = V(None, P), V(None, P, C.c_char_p)
SPAWN, NOTICE = V(C.c_int, P, C.c_char_p, C.POINTER(C.c_char_p)), V(C.c_int, P, C.POINTER(Notice))


class Host(C.Structure):
    _fields_ = [('abi', C.c_uint32), ('size', C.c_uint32), ('ctx', P), ('refresh', REFRESH), ('enter', P), ('leave', P),
                ('message', P), ('log', TEXT), ('parcel', P), ('dir', C.c_char_p), ('app', P), ('caps', C.c_uint32), ('gfx', P),
                ('request_leave', P), ('data_dir', C.c_char_p), ('spawn', SPAWN), ('page', P), ('screen', P), ('options', P),
                ('popup', P), ('notice', NOTICE), ('form', P)]


Text = (C.c_char * 64) * 32


class Module(C.Structure):
    _fields_ = [('abi', C.c_uint32), ('size', C.c_uint32), ('init', V(C.c_int, C.POINTER(Host), C.POINTER(P))),
                ('shutdown', V(None, P)), ('rows', V(C.c_int, P, C.POINTER(Text), C.c_int)), ('select', V(C.c_int, P, C.c_int)),
                ('event', V(C.c_int32, P, C.c_uint32, C.c_uint32, P))]


@unittest.skipUnless(sys.platform == 'linux' and KSH and CFW, 'needs Linux, mksh and CFW=')
class App(unittest.TestCase):
    def setUp(self):
        self.d = d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        self.state, self.pids, self.notices = d + '/state', [], []
        for name in ('nbt-m', 'alpina', 'stock'):
            os.makedirs(f'{d}/packs/{name}')
            open(f'{d}/packs/{name}/manifest.txt', 'w').close()
        for name in ('unit', 'half', 'Bad Name'):
            os.makedirs(f'{d}/packs/{name}')
        open(f'{d}/packs/Bad Name/manifest.txt', 'w').close()
        with open(HERE + '/run.sh') as f:
            script = f.read()
        self.assertIn('STATE=/dev/shmem/bootscreen.state\n', script)
        self.assertIn('INSTALLER=/dev/shmem/bootscreen.installer ', script)
        self.write('run.sh', script.replace('/dev/shmem/bootscreen.', d + '/').replace('/bin/ksh "', KSH + ' "'))
        self.write('flash.sh', FLASH)
        self.plan('echo "Picture: stock"; exit 0')
        subprocess.run(['gcc', '-std=gnu89', '-Wall', '-Wextra', '-Werror', '-Wno-format-truncation', '-Wno-stringop-truncation',
                        '-shared', '-fPIC', '-pthread', f'-DSTATE="{self.state}"', f'-DUSB0="{d}/none"', f'-DUSB1="{d}/packs"',
                        '-DPOLL_US=10000', '-I', CFW + '/include', HERE + '/bootscreen.c', '-o', d + '/app.so'], check=True)
        self.addCleanup(self.close)
        self.module = None

    def write(self, name, text):
        with open(f'{self.d}/{name}', 'w') as f:
            f.write(text)

    def plan(self, text):
        self.write('plan', text + '\n')

    def spawn(self, ctx, path, argv):
        args, i = [], 0
        while argv[i]:
            args.append(argv[i])
            i += 1
        self.assertEqual(path, b'/bin/ksh')
        env = dict(os.environ, BOOT_DEV='/must/not/arrive', BOOT_LOCK='/must/not/arrive')
        pid = os.posix_spawn(KSH, args, env, file_actions=[(os.POSIX_SPAWN_CLOSE, 0)])
        self.pids.append(pid)
        return pid

    def open(self):
        """like HmiMain loading the app"""
        lib = shutil.copy(self.d + '/app.so', f'{self.d}/app{time.time()}.so')      # fresh static data each time
        query = C.CDLL(lib).cicfw_module_query
        query.restype = C.POINTER(Module)
        self.host = Host(abi=1, dir=self.d.encode(), caps=128 + 64, refresh=REFRESH(lambda c: None), log=TEXT(lambda c, t: None),
                         spawn=SPAWN(self.spawn), notice=NOTICE(lambda c, n: self.notices.append(n[0].text.decode()) or 0))
        self.host.size = C.sizeof(Host)
        self.module, self.me = query()[0], P()
        self.assertEqual(self.module.init(C.byref(self.host), C.byref(self.me)), 0)

    def close(self):
        if self.module:
            self.module.shutdown(self.me)
            self.module = None

    def rows(self):
        text = Text()
        n = self.module.rows(self.me, C.byref(text), 32)
        rows = [text[i].value.decode() for i in range(n)]
        self.assertLessEqual(max(map(len, rows)), 40, rows)                         # wider ones are cut on the screen
        return rows

    def wait(self, what, there=True):
        end = time.time() + 10
        while time.time() < end:
            rows = self.rows()
            if any(what in r for r in rows) == there:
                return rows
            time.sleep(0.01)
        self.fail(f'{what!r}: {rows}')

    def press(self, what):
        rows = self.wait(what)
        n = max(i for i, r in enumerate(rows) if what in r)                            # the texts above can have the same words
        self.module.select(self.me, n)
        return n

    def ready(self):
        self.open()
        return self.wait('Picture now: stock')

    def calls(self):
        try:
            with open(self.d + '/calls') as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def write_picture(self):
        self.press('Choose a picture')
        self.press('nbt-m')
        self.press('YES')

    # ---- tests

    def test_list_and_apply(self):
        rows = self.ready()
        self.assertEqual(self.calls(), [f'{self.d}/packs check|'])                  # and no override came in
        self.press('Choose a picture')
        self.assertEqual(self.wait('Back'), ['Back', 'alpina', 'nbt-m', '1 not shown: too many, or bad name'])
        self.press('nbt-m')
        self.assertIn('Write: nbt-m', self.rows())
        self.plan('echo "OK: written"; exit 0')
        self.press('YES')
        self.assertIn('Picture now: nbt-m', self.wait('DONE'))
        self.assertEqual(self.calls()[1:], [f'{self.d}/packs apply nbt-m yes|'])
        self.press('Restore')
        self.press('YES')
        self.wait('Picture now: stock')
        self.assertEqual(self.calls()[2:], [f'{self.d}/packs apply stock yes|'])

    def test_every_exit_code(self):
        good = 'The unit starts normally'
        expect = {0: ('DONE', None), 1: ('REFUSED', good), 2: ('FAILED', good), 3: ('RECOVERY MODE IS ON', 'restore the original'),
                  4: ('Broken picture', 'DO NOT SWITCH OFF OR RESTART'), 5: ('REFUSED', 'NOT KNOWN if the unit'),
                  6: ('NO RESULT', 'NOT KNOWN'), 127: ('NO RESULT', 'NOT KNOWN'), 255: ('NO RESULT', 'NOT KNOWN')}
        self.ready()
        for code, (first, second) in expect.items():
            with self.subTest(code):
                self.run_to('exit 0', 'DONE')                                      # ends the warning of the code before
                self.assertEqual(self.notices[-1], '')
                self.plan(f'echo "FAILED: reason {code}"; echo "**"; echo "more"; exit {code}')
                self.press('Restore')
                self.press('YES')
                rows = self.wait(first)
                self.assertEqual(rows[0].startswith('DONE'), code == 0)
                if second:
                    self.assertTrue(any(second in r for r in rows), rows)
                    self.assertIn(f'FAILED: reason {code}', rows)
                self.assertEqual(good in rows, code in (1, 2))
                self.assertEqual('Choose a picture' in rows, code < 4 or code == 5)
                self.assertEqual('DO NOT SWITCH OFF OR RESTART' in rows or 'Do not switch off. Read the flash again' in rows, code > 3)
                fixed = {3: 'Boot picture: RECOVERY MODE IS ON', 4: 'Boot picture: DO NOT SWITCH OFF'}
                time.sleep(0.05)
                self.assertEqual(self.notices[-1], fixed.get(code, fixed[4] if code > 4 else ''))

    def run_to(self, plan, what):
        self.plan(plan)
        self.press('Restore')
        self.press('YES')
        rows = self.wait(what)
        time.sleep(0.05)
        return rows

    def refused(self):
        """Read the flash again, refused with 5 (the lock of a killed flasher)"""
        self.plan('echo "REFUSED: already running"; exit 5')
        self.press('Read the flash again')
        rows = self.wait('REFUSED: already running')
        time.sleep(0.05)
        return rows

    def test_warning_stays(self):
        """5 and a run that goes on do not end the warning of 3, 4 or a killed flasher; 0, 1, 2 do. Also after the app was opened again."""
        off, on = 'Boot picture: DO NOT SWITCH OFF', 'Boot picture: RECOVERY MODE IS ON'
        self.ready()
        self.plan('echo "Writing the picture."; sleep 30')
        self.write_picture()
        self.wait('Writing the picture.')
        os.kill(self.pids[-1], signal.SIGKILL)
        self.wait('NO RESULT')
        for before in ('killed', 4, 3):
            with self.subTest(before):
                if before != 'killed':
                    self.run_to(f'exit {before}', {4: 'Broken picture', 3: 'RECOVERY MODE IS ON'}[before])
                for again in range(3):
                    rows = self.refused()
                    self.assertEqual('DO NOT SWITCH OFF OR RESTART' in rows, before != 3)
                    self.assertEqual('REFUSED. RECOVERY MODE IS STILL ON' in rows, before == 3)
                    self.assertEqual('Choose a picture' in rows, before == 3)
                    self.assertEqual(self.notices[-1], on if before == 3 else off)
                    if again == 1:
                        self.close()
                        self.assertEqual(self.notices[-1], '')                     # nobody could remove it later
                        self.open()
                        self.assertEqual(self.wait('REFUSED: already running'), rows)
                self.notices.clear()
                self.plan('sleep 0.3; echo "Picture: stock"; exit 0')
                self.press('Read the flash again')
                self.wait('RECOVERY MODE IS ON' if before == 3 else 'DO NOT SWITCH OFF OR RESTART')
                self.wait('Picture now: stock')
                time.sleep(0.05)
                self.assertEqual(self.notices, [''])                               # stayed during the run, then went
        for code in (1, 2):
            self.run_to('exit 4', 'Broken picture')
            self.run_to(f'exit {code}', 'The unit starts normally')
            self.assertEqual(self.notices[-1], '')

    def test_installer_running(self):
        """CFW's installer on the stick may restart the unit: nothing is written while it runs"""
        self.ready()
        self.write('installer', f'{os.getpid()}\n')
        self.press('Restore')
        self.press('YES')
        self.assertIn('The unit starts normally', self.wait('REFUSED'))
        self.press('Read the flash again')                                         # only reads
        self.wait('Picture now: stock')
        self.assertEqual([c.split()[1] for c in self.calls()], ['check|', 'check|'])
        self.write('installer', '999999999\n')
        self.run_to('exit 0', 'DONE')

    def test_pid_used_again(self):
        self.write('state', f'RUN {os.getpid()} apply nbt-m\nBEFORE 0\nOK: written\nEND 0\n')
        self.open()
        self.wait('DONE')
        self.run_to('exit 0', 'Picture now: stock')

    def test_killed_is_never_success(self):
        self.ready()
        self.plan('echo "OK: written"; sleep 30')
        self.write_picture()
        self.wait('OK: written')
        os.kill(self.pids[-1], signal.SIGKILL)
        self.assertNotIn('DONE', ' '.join(self.wait('NO RESULT')))

    def test_cannot_be_started(self):
        self.ready()
        os.remove(self.d + '/run.sh')
        self.press('Restore')
        self.press('YES')
        self.wait('NO RESULT')                                                     # not the result of the check before

    def test_running(self):
        """no second start, survives the end of the app, shown again by the next one"""
        self.ready()
        self.plan('while [ ! -e "${0%/*}/go" ]; do sleep 0.05; done; echo "OK: written"; exit 0')
        self.write_picture()
        rows = self.wait('WORKING')
        self.assertIn('DO NOT SWITCH OFF OR RESTART', rows)
        for n in range(-1, 33):
            self.module.select(self.me, n)
        self.close()
        self.open()
        self.wait('WORKING')
        self.assertEqual(self.notices[-1], 'Boot picture: working. DO NOT SWITCH OFF')
        rc = subprocess.run([KSH, self.d + '/run.sh', 'x', 'check']).returncode    # nor by hand
        self.assertEqual(rc, 1)
        self.assertEqual(len(self.calls()), 2)
        self.write('go', '')
        self.assertIn('Picture now: nbt-m', self.wait('DONE'))

    def test_one_press_never_confirms(self):
        for n in range(20):
            os.makedirs(f'{self.d}/packs/p{n:02}')
            open(f'{self.d}/packs/p{n:02}/manifest.txt', 'w').close()
        self.ready()
        for way in [['Restore'], ['Recovery test'], *(['Choose a picture', f'p{n:02}'] for n in range(20))]:
            with self.subTest(way):
                for what in way:
                    n = self.press(what)
                rows = self.rows()
                self.assertEqual(sum(r.startswith('YES') for r in rows), 1)
                n = min(n, len(rows) - 1)                                          # where the HMI has the cursor now
                self.assertFalse(rows[n].startswith('YES'), rows)
                self.module.select(self.me, n)
                time.sleep(0.03)
                self.assertEqual(len(self.calls()), 1)
                if 'Cancel' in self.rows():
                    self.press('Cancel')

    def test_recovery_test(self):
        self.ready()
        self.plan('echo "FPGA sector: erased"; exit 3')
        self.press('Recovery test')
        self.press('YES')
        rows = self.wait('RECOVERY MODE IS ON')
        self.assertEqual(self.calls()[1:], [f'{self.d}/packs arm yes|'])
        self.assertNotIn('Recovery test (ends with the original)', rows)

    def test_no_stick(self):
        shutil.move(self.d + '/packs', self.d + '/away')
        self.open()
        rows = self.wait('No packs found')
        self.assertEqual(self.calls(), [])
        self.assertNotIn('Choose a picture', rows)
        self.assertIn('Restore the original picture', rows)

    def test_damaged_state_file(self):
        for text in ('', 'RUN', 'RUN 0 apply x\n', 'RUN 999999999 apply x\nEND 0', 'RUN 999999999 apply x\nEND 0\nmore\n',
                     'RUN 999999999 apply x\nxEND 0\n', 'RUN 999999999 apply x\n' + 'y' * 255 + 'END 0\n', 'END 0\n'):
            with self.subTest(text):
                self.write('state', text)
                self.open()
                self.wait('NO RESULT')
                self.close()


if __name__ == '__main__':
    unittest.main()
