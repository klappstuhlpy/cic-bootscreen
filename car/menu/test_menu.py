"""Tests for the menu: the real pages.h, knob.h and run.sh, with a fake flash.sh and a made-up knob. No BMW data, no device.

    python3 -m unittest -v test_menu      (Linux/WSL; needs gcc and mksh: PATH or $KSH_BIN)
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

# prints its arguments; what it does comes from the file "plan"
FLASH = '''echo "$*|${BOOT_DEV:-}${BOOT_WORK:-}${BOOT_LOCK:-}${BOOT_TOOLS:-}" >> "${0%/*}/calls"
. "${0%/*}/plan"
'''

# what menu.c does around pages.h, without screen and HmiMain
GLUE = r'''
#include "pages.h"
static int (*spawner)(char **);
static short pos;
static unsigned long ms = 5000, step = 1000;
static int spawn_ksh(char **argv) { return spawner(argv); }
static void feed(int push) { im_event e; memset(&e, 0, sizeof e); e.pos = pos; e.push = push; e.ms = ms; ui_knob(&e); }
static void shown(void) { if (ui.fresh) feed(0); ui_drawn(ms); }
/* one reading of the knob dt after the last one; draw: the screen is drawn after it */
void t_event(int turn, int push, int dt, int draw) { pos += turn; ms += dt; feed(push); if (draw) shown(); }
void t_screen(int w, int h) { screen_w = w; screen_h = h; }
void t_start(int knob, int (*f)(char **)) { spawner = f; pos = 7; ui_start(knob); shown(); }
int t_poll(void) { int r = ui_poll(); shown(); return r; }
void t_turn(int n) { for (; n; n -= n > 0 ? 1 : -1) t_event(n > 0 ? 1 : -1, 0, step, 1); }
void t_step(int n) { step = n; }
void t_press(void) { t_event(0, 1, step, 1); t_event(0, 0, step, 1); }
int t_choose(int n) { ui_choose(n); shown(); return ui.quit; }
int t_get(int what) { return what == 0 ? ui.nlines : what == 1 ? ui.nrows : what == 2 ? ui.m.sel : what == 3 ? ui.quit : ui_idle_end(); }
const char *t_line(int i) { return ui.lines[i].text; }
int t_tone(int i) { return ui.lines[i].tone; }
const char *t_row(int i) { return ui.rows[i].text; }
/* a press that was queued before a new page is on the screen: how many events are left, and do they press? */
int t_queue(void)
{
    static im_events q;
    im_ctrl c;
    im_event e;
    im_menu m;
    int n = 0;
    memset(&c, 0, sizeof c);
    im_events_init(&q, &c, 1);
    c.pos = 1; im_events_read(&q, 0, &c, 1);
    c.push = 1; im_events_read(&q, 0, &c, 2);
    im_events_restart(&q);
    im_menu_init(&m, 2);
    while (im_events_next(&q, &e)) n += im_menu_feed(&m, 0, e.pos, e.push) == IM_MENU_NONE ? 1 : 100;
    return n;
}
'''

SPAWN = C.CFUNCTYPE(C.c_int, C.POINTER(C.c_char_p))
WARNS = ('DO NOT SWITCH OFF OR RESTART', 'RECOVERY MODE IS ON', 'REFUSED. RECOVERY MODE IS STILL ON')


@unittest.skipUnless(sys.platform == 'linux' and KSH, 'needs Linux and mksh')
class Menu(unittest.TestCase):

    def setUp(self):
        self.d = d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        self.pids = []
        for name in ('nbt-m', 'alpina', 'stock'):
            os.makedirs(f'{d}/stick/packs/{name}')
            open(f'{d}/stick/packs/{name}/manifest.txt', 'w').close()
        for name in ('unit', 'half', 'Bad Name'):
            os.makedirs(f'{d}/stick/packs/{name}')
        open(f'{d}/stick/packs/Bad Name/manifest.txt', 'w').close()
        with open(HERE + '/../stick/run.sh') as f:
            script = f.read()
        self.assertIn('STATE=/dev/shmem/bootscreen.state\n', script)
        self.write('bootscreen-run.sh', script.replace('/dev/shmem/', d + '/').replace('/bin/ksh "', KSH + ' "'))
        self.write('bootscreen-flash.sh', FLASH)
        self.write('bootscreen.stick', d + '/stick\n')
        self.plan('echo "Picture: stock"; exit 0')
        self.write('glue.c', GLUE)
        subprocess.run(['gcc', '-std=gnu99', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function', '-Wno-format-truncation',
                        '-Wno-stringop-truncation', '-shared', '-fPIC', f'-DRAM="{d}/bootscreen"', f'-DTESTED="{d}/recovery-ok"', '-I', HERE, d + '/glue.c', '-o',
                        d + '/menu.so'], check=True)

    def write(self, name, text):
        with open(f'{self.d}/{name}', 'w') as f:
            f.write(text)

    def plan(self, text):
        self.write('plan', text + '\n')

    def spawn(self, argv):
        args = []
        while argv[len(args)]:
            args.append(argv[len(args)])
        if not os.path.exists(self.d + '/bootscreen-run.sh'):
            return -1
        env = dict(os.environ, BOOT_DEV='/must/not/arrive', BOOT_LOCK='/must/not/arrive')
        pid = os.posix_spawn(KSH, args, env, file_actions=[(os.POSIX_SPAWN_CLOSE, 0)])
        self.pids.append(pid)
        return pid

    def open(self, knob=1, screen=(0, 0)):
        """like the stick being inserted"""
        lib = shutil.copy(self.d + '/menu.so', f'{self.d}/menu{time.time()}.so')    # fresh static data each time
        self.ui = C.CDLL(lib)
        self.ui.t_line.restype = self.ui.t_row.restype = C.c_char_p
        self.callback = SPAWN(self.spawn)
        self.ui.t_screen(*screen)
        self.ui.t_start(knob, self.callback)

    def lines(self):
        lines = [self.ui.t_line(i).decode() for i in range(self.ui.t_get(0))]
        for i, text in enumerate(lines):
            self.assertLessEqual(len(text), 44 if self.ui.t_tone(i) == 3 else 63, text)     # what fits on the 800 pixel screen
        return lines

    def rows(self):
        return [self.ui.t_row(i).decode() for i in range(self.ui.t_get(1))]

    def wait(self, what, row=False):
        end = time.time() + 10
        while time.time() < end:
            self.ui.t_poll()
            texts = self.rows() if row else self.lines()
            if any(what in t for t in texts):
                return self.lines()
            time.sleep(0.01)
        self.fail(f'{what!r}: {self.lines()} {self.rows()}')

    def press(self, what):
        """turn the knob to this row and press"""
        self.wait(what, row=True)
        n = next(i for i, r in enumerate(self.rows()) if what in r)
        self.ui.t_turn(n - self.ui.t_get(2))
        self.assertEqual(self.ui.t_get(2), n)
        self.ui.t_press()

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

    def run_to(self, plan, what):
        self.plan(plan)
        self.press('Restore')
        self.press('YES')
        return self.wait(what)

    # ---- tests

    def test_list_and_apply(self):
        lines = self.ready()
        packs = self.d + '/stick/packs'
        self.assertEqual(self.calls(), [f'{packs} check|'])                         # and no override came in
        self.press('Choose a picture')
        self.assertEqual(self.rows(), ['Back', 'alpina', 'nbt-m'])
        self.assertEqual(self.lines(), ['1 not shown: too many, or bad name'])
        self.press('nbt-m')
        lines = self.lines()
        self.assertIn('Write: nbt-m', lines)
        self.assertTrue(any('one car only' in t and 'Charger' in t for t in lines))
        self.plan('echo "OK: written"; exit 0')
        self.press('YES')
        self.assertIn('Picture now: nbt-m', self.wait('DONE'))
        self.assertEqual(self.calls()[1:], [f'{packs} apply nbt-m yes|'])
        self.press('Choose a picture')
        self.assertEqual(self.rows(), ['Back', 'alpina', 'nbt-m (in flash)'])
        self.press('Back')
        self.press('Restore')
        self.press('YES')
        self.wait('Picture now: stock')
        self.assertEqual(self.calls()[2:], [f'{packs} apply stock yes|'])

    def test_grey_other_screen_size(self):
        for name in ('m-1280x480', 'm-800x480'):
            os.makedirs(f'{self.d}/stick/packs/{name}')
            open(f'{self.d}/stick/packs/{name}/manifest.txt', 'w').close()
        self.open(screen=(1280, 480))
        self.wait('Picture now: stock')
        self.press('Choose a picture')
        self.assertEqual(self.rows(), ['Back', 'alpina', 'm-1280x480', 'm-800x480 (does not fit this screen)', 'nbt-m'])
        self.press('m-800x480')                                         # nothing happens, the cursor stays
        self.assertEqual((self.ui.t_get(2), len(self.rows())), (3, 5))
        self.assertEqual(len(self.calls()), 1)
        self.press('m-1280x480')
        self.assertIn('Write: m-1280x480', self.lines())
        self.open()                                                     # size not known: nothing is grey
        self.wait('Picture now: stock')
        self.press('Choose a picture')
        self.assertEqual(self.rows(), ['Back', 'alpina', 'm-1280x480', 'm-800x480', 'nbt-m'])

    def test_recovery_not_tested(self):
        warning = 'Recovery NOT TESTED on this unit'
        self.ready()
        self.press('Choose a picture')
        self.press('nbt-m')
        self.assertIn(warning, self.lines())
        self.press('Cancel')
        self.press('Restore')                                           # never on the way back to the original
        self.assertNotIn(warning, self.lines())
        self.press('Cancel')
        self.write('recovery-ok', '')
        self.press('Choose a picture')
        self.press('nbt-m')
        self.assertNotIn(warning, self.lines())

    def test_every_exit_code(self):
        good, off = 'The unit starts normally', 'DO NOT SWITCH OFF OR RESTART'
        expect = {0: ('DONE', None), 1: ('REFUSED. This run wrote nothing', good), 2: ('FAILED. The new picture', good),
                  3: ('RECOVERY MODE IS ON', 'restore the original'), 4: ('Broken picture', off), 5: ('REFUSED. This run', 'NOT KNOWN if the unit'),
                  6: ('NO RESULT', 'NOT KNOWN'), 127: ('NO RESULT', 'NOT KNOWN'), 137: ('NO RESULT', off), 255: ('NO RESULT', 'NOT KNOWN')}
        self.ready()
        seen = set()
        for code, (first, second) in expect.items():
            with self.subTest(code):
                self.run_to('exit 0', 'DONE')                                       # ends the warning of the code before
                self.assertTrue(self.ui.t_get(4))
                lines = self.run_to(f'echo "FAILED: reason {code}"; echo "**"; echo "more"; exit {code}', first)
                self.assertEqual('DONE' in lines, code == 0)
                if second:
                    self.assertTrue(any(second in t for t in lines), lines)
                    self.assertIn(f'FAILED: reason {code}', lines)
                self.assertEqual(good in lines, code in (1, 2))
                self.assertEqual(off in lines, code > 3)
                rows = self.rows()
                self.assertEqual('Choose a picture' in rows, code < 4 or code == 5)
                self.assertEqual('Close' in rows, code < 3 or code == 5)
                self.assertEqual(any('Restart' in r for r in rows), code == 0)
                self.assertEqual(bool(self.ui.t_get(4)), code < 3)                  # may close by itself
                if code < 6:
                    seen.add(tuple(t for t in lines if 'reason' not in t))
        self.assertEqual(len(seen), 6)

    def refused(self):
        """Read the flash again, refused with 5 (the lock of a killed flasher)"""
        self.plan('echo "REFUSED: already running"; exit 5')
        self.press('Read the flash again')
        return self.wait('REFUSED: already running')

    def test_warning_stays(self):
        """5 and a run that goes on do not end the warning of 3, 4 or a killed flasher; 0, 1, 2 do. Also after the stick was pulled."""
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
                    lines = self.refused()
                    self.assertEqual('DO NOT SWITCH OFF OR RESTART' in lines, before != 3)
                    self.assertEqual('REFUSED. RECOVERY MODE IS STILL ON' in lines, before == 3)
                    self.assertEqual('Choose a picture' in self.rows(), before == 3)
                    self.assertNotIn('Close', self.rows())
                    self.assertFalse(any('Restart' in r for r in self.rows()))
                    self.assertFalse(self.ui.t_get(4))
                    if again == 1:
                        self.open()
                        self.assertEqual(self.wait('REFUSED: already running'), lines)
                self.plan('sleep 0.3; echo "Picture: stock"; exit 0')
                self.press('Read the flash again')
                self.wait('RECOVERY MODE IS ON' if before == 3 else 'DO NOT SWITCH OFF OR RESTART')
                self.assertEqual(self.rows(), [])                                   # no way out while it runs
                while not any('Picture now' in t for t in self.lines()):
                    self.assertTrue(set(self.lines()) & set(WARNS))
                    self.assertFalse(self.ui.t_get(4))
                    self.ui.t_poll()
                self.assertFalse(set(self.lines()) & set(WARNS))
        for code in (1, 2):
            self.run_to('exit 4', 'Broken picture')
            self.run_to(f'exit {code}', 'The unit starts normally')
            self.assertTrue(self.ui.t_get(4))

    def test_stick_pulled(self):
        """The menu may close by itself only without a warning; a stick in another folder is found again"""
        self.ready()
        self.run_to('exit 4', 'Broken picture')
        shutil.move(self.d + '/stick', self.d + '/umass2')
        for _ in range(9):
            self.ui.t_poll()
        self.assertIn('DO NOT SWITCH OFF OR RESTART', self.lines())
        self.assertFalse(self.ui.t_get(4))
        self.write('bootscreen.stick', self.d + '/umass2\n')
        for _ in range(9):
            self.ui.t_poll()
        self.run_to('exit 0', 'DONE')
        self.assertEqual(self.calls()[-1], f'{self.d}/umass2/packs apply stock yes|')

    def test_pid_used_again(self):
        self.write('bootscreen.state', f'RUN {os.getpid()} apply nbt-m\nBEFORE 0\nOK: written\nEND 0\n')
        self.open()
        self.wait('DONE')
        self.run_to('exit 0', 'Picture now: stock')

    def test_killed_is_never_success(self):
        self.ready()
        self.plan('echo "OK: written"; sleep 30')
        self.write_picture()
        self.wait('OK: written')
        os.kill(self.pids[-1], signal.SIGKILL)
        self.assertNotIn('DONE', self.wait('NO RESULT'))

    def test_cannot_be_started(self):
        self.ready()
        os.remove(self.d + '/bootscreen-run.sh')
        self.press('Restore')
        self.press('YES')
        self.wait('NO RESULT')                                                      # not the result of the check before

    def test_steps(self):
        self.ready()
        texts = ('Comparing, please wait.', 'Do not switch off, do not leave the unit alone. Erasing the FPGA sector.', 'Writing the picture.',
                 'Writing the FPGA sector back.')
        with open(HERE + '/../flash.sh') as f:
            flash = f.read()
        self.plan('n=0; while [ $n -lt 5 ]; do n=$((n + 1)); [ -e "${0%/*}/t$n" ] || { n=$((n - 1)); sleep 0.05; continue; }; '
                  'cat "${0%/*}/t$n"; done; exit 0')
        self.write_picture()
        for n, text in enumerate(texts, 1):
            self.assertIn(f'say "{text}"', flash)
            self.write(f'tmp{n}', text + '\n')
            os.rename(f'{self.d}/tmp{n}', f'{self.d}/t{n}')
            self.wait(text[:30])
            self.wait(f'Step {n} of 4')
        self.write('t5', '')
        self.wait('DONE')

    def test_running(self):
        """no second start, survives the end of the menu, shown again by the next one"""
        self.ready()
        self.plan('while [ ! -e "${0%/*}/go" ]; do sleep 0.05; done; echo "OK: written"; exit 0')
        self.write_picture()
        self.assertIn('DO NOT SWITCH OFF OR RESTART', self.wait('WORKING'))
        self.assertEqual(self.rows(), [])
        self.ui.t_turn(3)
        self.ui.t_press()
        for n in range(-1, 33):
            self.assertEqual(self.ui.t_choose(n), 0)
        self.assertFalse(self.ui.t_get(4))
        self.open()
        self.assertIn('DO NOT SWITCH OFF OR RESTART', self.wait('WORKING'))
        self.open(knob=0)
        self.assertIn('DO NOT SWITCH OFF OR RESTART', self.wait('WORKING'))
        self.open()
        rc = subprocess.run([KSH, self.d + '/bootscreen-run.sh', 'x', 'check']).returncode     # nor by hand
        self.assertEqual(rc, 1)
        self.assertEqual(len(self.calls()), 2)
        self.write('go', '')
        self.assertIn('Picture now: nbt-m', self.wait('DONE'))

    def test_two_starts_at_once(self):
        """run.sh from two menus at the same time: one runs, the other leaves its file alone"""
        with open(self.d + '/bootscreen-run.sh') as f:
            script = f.read()
        begin = '    exec < /dev/null > $STATE'
        self.assertIn(begin, script)
        self.write('bootscreen-run.sh', script.replace(begin, '    sleep 0.3\n' + begin))     # between looking and writing
        self.plan('while [ ! -e "${0%/*}/go" ]; do sleep 0.05; done; echo "OK: written"; exit 0')
        for _ in range(3):
            runs = [subprocess.Popen([KSH, self.d + '/bootscreen-run.sh', 'x', 'apply', 'nbt-m', 'yes']) for _ in range(4)]
            end = time.time() + 15
            while sum(r.poll() is None for r in runs) > 1 and time.time() < end:
                time.sleep(0.05)
            self.assertEqual(sorted(str(r.poll()) for r in runs), ['1', '1', '1', 'None'])
            self.write('go', '')
            self.assertEqual(sorted(r.wait() for r in runs), [0, 1, 1, 1])
            os.remove(self.d + '/go')
            with open(self.d + '/bootscreen.state') as f:
                self.assertRegex(f.read(), r'^RUN \d+ apply nbt-m\nBEFORE 0\nOK: written\nEND 0\n$')
        self.plan('exit 0')
        self.write('bootscreen.state.lock', '999999999\n')                           # left by a killed one
        self.assertEqual(subprocess.run([KSH, self.d + '/bootscreen-run.sh', 'x', 'check']).returncode, 0)
        self.assertFalse(os.path.exists(self.d + '/bootscreen.state.lock'))

    def test_one_press_never_confirms(self):
        for n in range(20):
            os.makedirs(f'{self.d}/stick/packs/p{n:02}')
            open(f'{self.d}/stick/packs/p{n:02}/manifest.txt', 'w').close()
        self.ready()
        for way in [['Restore'], ['Recovery test'], *(['Choose a picture', f'p{n:02}'] for n in range(20))]:
            with self.subTest(way):
                for what in way:
                    self.press(what)
                rows = self.rows()
                self.assertEqual([r.startswith('YES') for r in rows], [False, True])
                self.assertEqual(self.ui.t_get(2), 0)
                self.ui.t_press()                                                   # again, without turning
                time.sleep(0.03)
                self.assertEqual(len(self.calls()), 1)
                self.assertIn('Picture now: stock', self.lines())
        self.assertEqual(self.ui.t_queue(), 1)                                      # pressed before the page was there: dropped

    def test_late_turns(self):
        """turns that arrive after the press that opened the confirmation page do not reach YES"""
        self.ready()
        self.ui.t_step(300)
        self.press('Restore')
        self.ui.t_turn(9)
        self.ui.t_press()
        self.assertEqual((self.ui.t_get(2), self.rows()[0]), (0, 'Cancel'))
        time.sleep(0.03)
        self.assertEqual(len(self.calls()), 1)
        self.ui.t_step(1000)
        self.press('YES')
        self.wait('DONE')

    def confirm(self):
        self.press('Restore')
        self.ui.t_event(0, 0, 5000, 1)
        self.assertEqual((self.ui.t_get(2), self.rows()[0]), (0, 'Cancel'))

    def nothing_started(self):
        time.sleep(0.03)
        self.assertEqual(len(self.calls()), 1)
        self.assertEqual(self.lines()[0], 'Write: the original picture')            # still asks

    def test_slip_while_pressing(self):
        """a turn in the same reading as the press, or just before it, does not choose YES"""
        self.ready()
        self.confirm()
        self.ui.t_event(1, 1, 5000, 1)
        self.nothing_started()
        self.ui.t_event(0, 0, 20, 1)
        self.ui.t_event(-1, 0, 1000, 1)
        self.ui.t_event(1, 0, 5000, 1)                                              # on YES, then 20 ms later the press
        self.ui.t_event(0, 1, 20, 1)
        self.nothing_started()
        self.ui.t_event(0, 0, 20, 1)
        self.ui.t_event(0, 1, 550, 1)
        self.nothing_started()
        self.ui.t_event(0, 0, 20, 1)
        self.ui.t_event(1, 1, 5000, 1)                                              # a turn that does not move the cursor
        self.nothing_started()
        self.ui.t_event(0, 0, 20, 1)
        self.ui.t_event(0, 1, 1000, 1)
        self.wait('DONE')

    def test_menu_held_up(self):
        """what was turned and pressed while the screen stood still does not choose YES, however late it arrives"""
        self.ready()
        self.ui.t_step(100)
        self.press('Restore')
        for turn, push, dt in ((1, 0, 100), (0, 1, 100), (0, 0, 100)):              # right after the page came, read much later
            self.ui.t_event(turn, push, dt, 0)
        self.nothing_started()
        self.assertEqual(self.ui.t_get(2), 0)
        self.ui.t_event(1, 0, 5000, 0)                                              # YES is not on the screen yet
        self.ui.t_event(0, 1, 2000, 0)
        self.nothing_started()
        self.ui.t_event(0, 0, 100, 1)
        self.ui.t_event(0, 1, -50, 1)                                               # pressed before it was
        self.nothing_started()
        self.ui.t_event(0, 0, 1000, 1)
        self.ui.t_event(0, 1, 100, 1)
        self.wait('DONE')

    def test_presses_only_reach_yes_by_turning(self):
        """whatever is pressed without turning in between: nothing is written"""
        self.ready()
        for first in range(len(self.rows())):
            self.open()
            self.wait('Picture now: stock')
            self.ui.t_turn(first)
            for _ in range(30):
                self.ui.t_press()
            time.sleep(0.2)
        self.assertEqual({c.split()[1] for c in self.calls()}, {'check|'})

    def test_recovery_test_and_restart(self):
        self.ready()
        self.plan('echo "FAILED: the FPGA sector could not be erased"; exit 3')      # perhaps half erased
        self.press('Recovery test')
        self.press('YES')
        self.assertIn('DO NOT SWITCH OFF OR RESTART', self.wait('recovery test FAILED'))
        self.assertFalse(any('Restart' in r or r == 'Close' for r in self.rows()))
        self.run_to('exit 0', 'DONE')
        os.remove(self.d + '/calls')
        done = 'Recovery test: only the FPGA tag was cleared.'
        with open(HERE + '/../flash.sh') as f:
            self.assertIn(f'left "{done}"', f.read())
        self.plan(f'echo "{done}"; exit 3')
        self.press('Recovery test')
        self.assertTrue(any('only one car so far' in t and 'charger' in t for t in self.lines()))
        self.press('YES')
        self.wait('RECOVERY MODE IS ON')
        self.assertEqual(self.calls(), [f'{self.d}/stick/packs arm yes|'])
        self.assertNotIn('Recovery test (ends with original)', self.rows())
        self.press('Restart the unit')
        self.assertIn('RECOVERY MODE IS ON', self.lines())
        self.ui.t_press()                                                           # Cancel
        self.assertEqual(self.ui.t_get(3), 0)
        self.press('Restart the unit')
        self.press('YES')
        self.assertEqual(self.ui.t_get(3), 2)
        self.assertEqual(len(self.calls()), 1)

    def test_close(self):
        self.ready()
        self.press('Close')
        self.assertEqual(self.ui.t_get(3), 1)
        self.open()
        self.run_to('exit 5', 'NOT KNOWN if the unit')
        self.press('Close')
        self.assertIn('NOT KNOWN if the unit starts normally', self.lines())
        self.assertEqual(self.ui.t_get(3), 0)
        self.press('YES')
        self.assertEqual(self.ui.t_get(3), 1)

    def test_no_knob(self):
        """nothing starts by itself, a warning is shown all the same"""
        self.open(knob=0)
        self.wait('knob cannot be read')
        self.assertEqual((self.rows(), self.calls()), ([], []))
        self.assertTrue(self.ui.t_get(4))
        self.write('bootscreen.state', 'RUN 999999999 apply x\nBEFORE 0\nEND 4\n')
        self.open(knob=0)
        self.wait('DO NOT SWITCH OFF OR RESTART')
        for n in range(-1, 5):
            self.ui.t_choose(n)
        self.ui.t_press()
        self.assertEqual((self.rows(), self.calls()), ([], []))
        self.assertFalse(self.ui.t_get(4))

    def test_no_stick(self):
        shutil.move(self.d + '/stick', self.d + '/away')
        self.open()
        self.wait('No packs found')
        self.assertEqual(self.calls(), [])
        self.assertNotIn('Choose a picture', self.rows())
        self.assertIn('Restore the original picture', self.rows())

    def test_damaged_state_file(self):
        for text in ('', 'RUN', 'RUN 0 apply x\n', 'RUN 999999999 apply x\nEND 0', 'RUN 999999999 apply x\nEND 0\nmore\n',
                     'RUN 999999999 apply x\nxEND 0\n', 'RUN 999999999 apply x\n' + 'y' * 255 + 'END 0\n', 'END 0\n'):
            with self.subTest(text):
                self.write('bootscreen.state', text)
                self.open()
                self.wait('NO RESULT')
                self.assertFalse(self.ui.t_get(4))


if __name__ == '__main__':
    unittest.main()
