# Bootscreen Swap: menu and USB stick

On a real unit (one F25) the read, the recovery test, one picture write and the restart have run. Restoring the original and writing from
the recovery system have not; those were run in the emulator or on the PC only. The stick must be **FAT32**: with exFAT no menu appears.

The menu is a small program on the stick. The unit starts it when the stick is inserted, it draws over the normal screen and is used with the
iDrive knob. It lists the packs on the stick and starts `flash.sh` ([flasher.md](flasher.md)). It has no flash logic of its own. No plugin framework and no
coding is needed. It is built from instmenu, the install menu of the CarPlay stick ([NOTICE](../NOTICE)).

## Build the stick

Needs Linux or WSL, Docker, the QNX 6.3.2 SDK (Docker image `bmw-cic-sh4-sdk:qnx632`) and your packs ([README](../README.md#make-the-stick)).

```
SDK=/path/to/qnx632-sdk sh car/menu/build.sh                  # Linux/WSL: out/menu, out/restart
python pc/build_stick.py --packs out/packs out/stick
```

Copy the content of `out/stick` to an empty FAT32 stick. It contains BMW data from your unit: do not share it.

| On the stick | |
|---|---|
| `copie_scr.sh` | started by the unit: `car/stick/stick.sh`, encoded the way the unit wants it |
| `BOOTSCREEN/` | `menu`, `run.sh`, `flash.sh`, `restart`, license and notice |
| `packs/` | output of `pc/bootpack.py`, not more than 28 pictures |
| `menu.txt` | written by the menu when it ends: its log. Or why it could not start |
| `recovery.txt`, `packs/report.txt` | written in the recovery system, and by the flasher |

## Use

1. **Charger connected, ignition on.** The menu cannot keep the unit awake: no safe way to do that was found in the firmware parts looked at.
2. Insert the stick when the unit is fully started. The menu comes up and first reads the flash (minutes, nothing is written).
3. Turn to choose, press to confirm. The very first turn step may only wake the knob.
4. `Recovery test` first, once, **with other ways in ready: telnet, and E-Sys with the firmware including the FPGA unit** ([Risk](safety.md#risk)). It has passed on one car
   only, and that did not need the stick to write there. If it does not start, only the serial console or a chip
   programmer is left, also untested. The test clears the 4-byte FPGA tag and leaves the unit in recovery mode.
   Then `Restart the unit`, insert the stick (if it is still in: pull it and insert it again), wait. **Only if `recovery.txt` ends with `restarting`
   and the unit starts normally again, the test is passed.** `Restore the original picture` in the menu also ends recovery mode, but proves
   nothing about a later interruption. The test always ends with the original picture.
5. `Choose a picture`, a picture, then turn to `YES, write it now` and press. The same for `Restore the original picture`. Wait for `DONE`, then
   `Restart the unit`.

   A picture whose name ends in another size than the screen's (`-800x480` on a 1280x480 screen) is grey, says `does not fit this screen`
   and cannot be chosen. A name without a size can always be chosen; if the screen size is not known, nothing is grey. The size in the name
   is that of the picture the pack was made from: every pack holds a 1280x480 and an 800x480 splash made from it.

   Before a picture is written, the page says `Recovery NOT TESTED on this unit` if no recovery test has ended well here (the stick in the
   recovery system leaves `/mnt/hbuser/bootscreen/recovery-ok`). A warning only, and never shown for the original picture. A test passed with
   a stick from before v0.1.0 left no file.

| | |
|---|---|
| ![menu](images/menu.png) | ![list](images/menu-list.png) |
| ![confirmation](images/menu-confirm.png) | ![running](images/menu-running.png) |
| ![done](images/menu-done.png) | ![recovery test](images/menu-recovery-test.png) |
| ![recovery mode](images/menu-recovery-mode.png) | ![no result after the flasher was killed](images/menu-no-result.png) |

Screenshots of the emulator with the fake flash described below.

## Rules the menu follows

- **Nothing is written without a choice.** The only exception is [the recovery system](#in-the-recovery-system). There is no countdown. Without a readable knob the menu shows the state and starts nothing.
- **A press without turning the knob never confirms.** Every question starts on `Cancel`. Turns and presses from before the question was on the
  screen are dropped, and the question takes no input until the knob has been still for 0.7 seconds. A press does not count together with a turn, within 0.7
  seconds after one, or if its row was not yet marked on the screen. So a slip of the knob while pressing does not choose `YES`.
- **One flasher at a time.** While it writes, the menu shows the step (4 steps, of very different length) and has no rows. `run.sh` refuses a second run, and so does the lock of `flash.sh`.
- **The flasher does not need the menu or the stick's script.** It is a process of its own with a lower priority than the normal screen, and
  runs from copies in RAM. It also copies the pack before it writes. If the menu crashes, it is started again, at most two times. Insert
  the stick again to see the state later. All the same, leave the stick in while it writes.
- **The menu stays while something is wrong.** After 3, 4 or no result there is no `Close`, and it does not end when the stick is pulled. Without a warning it closes
  after two minutes without input, or when the stick is pulled.
- **It never restarts the unit by itself.** `Restart the unit` is only there after `DONE` and after a recovery test that did erase the FPGA sector, and
  asks first. The script looks again: no lock, no half written picture (`/mnt/hbuser/bootscreen/writing`), and the last result is 0, or 3 from the
  recovery test with the line `Recovery test: only the FPGA tag was cleared.`

What is left on the unit: BMW's launcher keeps its decoded copy of the script, `/HBpersistence/copie_scr.sh`, as with every such stick. The flasher keeps the saved originals in
`/mnt/hbuser/bootscreen` (about 40 MB). Everything else is in RAM and gone after a restart.

## What the menu says

| Exit code of `flash.sh` | Menu |
|---|---|
| 0 | `DONE` (after writing), `Picture now: ...` |
| 1 | `REFUSED. This run wrote nothing` / `The unit starts normally` |
| 2 | `FAILED. The new picture is not there` / `The old or the original one is` / `The unit starts normally` |
| 3 | `RECOVERY MODE IS ON` / `Next start: the recovery system` / `To end it: restore the original picture` |
| 3, if the recovery test could not erase the FPGA sector | `DO NOT SWITCH OFF OR RESTART` / `The recovery test FAILED. NOT KNOWN what the next start does` / `Restore the original picture now` |
| 4 | `DO NOT SWITCH OFF OR RESTART` / `Broken picture, recovery mode is off` / `Write the original back now (row below)` |
| 5 | `DO NOT SWITCH OFF OR RESTART` / `REFUSED. This run wrote nothing` / `NOT KNOWN if the unit starts normally` |
| 5 after 3 | `REFUSED. RECOVERY MODE IS STILL ON` / `Next start: the recovery system` |
| 5 after 4 | like 5, with `The picture is still broken` |
| any other, killed, not started | `DO NOT SWITCH OFF OR RESTART` / `NO RESULT from the flasher. State of the flash: NOT KNOWN` / `Read the flash again` |

Below that is the reason, in the words of `flash.sh`. After 4 or no result only `Restore` and `Read the flash again` are offered.
A warning (3, 4, 5, no result) stays until a run ends with 0, 1 or 2. Another 5 does not end it, nor does inserting the stick again: `run.sh` keeps
it in `/dev/shmem/bootscreen.state`.
If the flasher was killed, its lock stays and every further run is refused (5) until the lock file is deleted by hand
(telnet: `/dev/shmem/bootscreen.lock`, only if `pidin arg` shows no `flashit` and no `flash.sh`) or the unit restarts. The menu does not delete it: it cannot know that no part still writes.
If it was killed while writing, do not restart: delete the lock, then restore. Without telnet only a restart is left, then
the way of the next section, which is untested. If nothing but reading was started since the unit was
switched on, a restart is no new risk: the unit has already started once with what is in the flash.

## In the recovery system

On one real unit (F25) the script started there and found the stick. It has not yet had to write the flash there, and its restart there did not show: if the screen stays black for 30 minutes, pull the stick, switch off and lock the car for 20 minutes.

There is no menu. Insert the same stick after the start and wait. A stick that is already inserted at the start is not run (BMW's
launcher, see below), so after a power failure pull it and insert it again. What happens then: if `flash.sh check` says "recovery mode" (3), the stick should write the
**original** picture back, switch recovery mode off and restart the unit. After a recovery test it only writes the FPGA sector back (nothing
if BMW's system has already done that) and restarts the unit, without touching the picture. In every other state it writes nothing. This needs no further confirmation, the menu says so before every write.
Result: `recovery.txt` (each step, added at the end) and `packs/report.txt` on the stick. No `recovery.txt` = the script did not start or did not
find the stick. Then only telnet is left, `flash.sh` by hand as in [safety.md](safety.md#do-the-recovery-test-first), or E-Sys with the FPGA unit. Do not cut the power before the unit
restarts by itself or `recovery.txt` shows the result.

**Never have this stick inserted while E-Sys programs the unit.** BMW's programming uses the same recovery system, and the script
could write to the flash and restart the unit in the middle of it. The script does nothing if only the first 4 bytes of the FPGA sector are zero and the
rest is intact, because that is how BMW's programming marks it (inferred, research-flash.md section 4), or if this cannot be checked. It does not recognise any later
moment of the programming for sure. Once inserted: wait for the result, or remove the stick **and restart the unit** before you use E-Sys.

## How the unit starts the script

Read from the code and the strings of BMW's `proc_scriptlauncher` (1123S, normal system; the recovery system has a build with the same
label). On one F25 the launcher did start it.

- When a stick is inserted, it decodes `copie_scr.sh` to `/HBpersistence/copie_scr.sh` and starts it with `ksh`. The first argument is the folder of the stick.
- It ignores sticks in the first 10 seconds after its own start. So a stick that is already in at the start is not run.
- It does not wait for the script, has no time limit for it and does not end it, also not when the stick is pulled. In the start configuration and the other
  BMW programs searched nothing was found that ends a long script either. What does end it is a restart of the unit: by BMW's
  watchdog, when the normal screen (HmiMain) crashes, or when the unit goes to sleep.
- A second insertion starts the script a second time. The second one sees the first, tells it where the stick is, and leaves.

`BOOTSCREEN/restart` calls `sysmgr_reboot()`, as the installer of the CarPlay stick does. Neither system has a command for it. The function is in
the `libc.so.2` of both.

## Emulator

`car/emulator/stage.sh` makes a copy of the stick for the emulated unit. Its scripts point to `/mnt/hbuser/fakeflash`, ordinary files, with
`car/emulator/flashit.c` instead of the unit's `flashit`; that one refuses every path below `/dev`.
The real `run.sh` and `stick.sh` clear all overrides of `flash.sh`, so nothing on the unit or the stick can point it anywhere else than `/dev/fs0`.

Start it on the unit with `ksh /fs/usb0/copie_scr.plain.sh /fs/usb0`. To try the part for the recovery system, first link any file to
`/usr/HBproject/Bootloader`.

## Proven and not proven

Emulator = the car's own HmiMain, `layermanager`, `ksh` and `cmp` (1123S Build 46) on emulated hardware.

| Proven | How |
|---|---|
| The menu is drawn over the normal screen, the knob drives it, and after `Close` screen and knob belong to HmiMain again | emulator, decoded script started by hand |
| List, confirmation, writing, `DONE`, active picture, restore, recovery test | emulator, fake flash |
| `restart`, chosen in the menu, reaches the kernel and stops the running system | emulator. It does not start again by itself there, so the restart itself is not proven |
| `flash.sh` killed while it writes: `NO RESULT`, and only `Restore` and `Read the flash again` are offered | emulator, fake flash |
| The menu killed while the flasher writes: it comes up again, the flasher goes on and ends well. The stick inserted again meanwhile | emulator, fake flash |
| The part for the recovery system writes the original back, ends recovery mode and calls `restart` | emulator, normal system with a marker file, fake flash after the recovery test |
| Every exit code, unknown codes, killed flasher, second start, menu closed and opened, damaged state file, double press, late turns, no knob, warnings that stay | `car/menu/test_menu.py`: the menu's logic and `run.sh`, fake `flash.sh` |
| When the script restarts the unit and when not, second insertion, every case of the recovery part | `pc/test_build_stick.py` |
| `layermanager` draws `splash_wide.png` of all 25 NBT packs and stock, every pixel equal | emulator, `cic test splash` of bmw-cic-emulator (commit 2797bf7) |
| A written flash starts from BMW's boot loader and `layermanager` draws the new picture exactly | our own patched emulator, 2026-12-30 |
| The launcher starts the script, the knob works, a picture is written (`DONE`), `Restart the unit` restarts it and it starts with that picture | one F25, 1123S Build 46, 2026-12-30. Reading the flash afterwards took about 7 minutes |

![all packs drawn by layermanager](images/layermanager-all.png)

**If `layermanager` cannot load the picture, it ends, and nothing is drawn at all** (emulator, there because of a missing PNG codec; not tested on a
car). So a wrong picture is not a cosmetic problem. All packs have the PNG format of the original (8-bit RGB, not interlaced, only
IHDR, IDAT, IEND), and `pc/bootpack.py` allows no other.

Not proven:

- On a car: restoring the original, and whether the unit stays awake long enough in other conditions than the one run.
- That the menu finds the knob on other firmware than 1123S. The search is instmenu's. If it fails, nothing can be chosen.
- `splash_narrow.png` (800x480): only decoded on the PC, never drawn by `layermanager`. The menu itself was only seen on 1280x480.
- Where the recovery system mounts the stick. The script takes the folder the launcher gives it, then looks in `/fs/usb0`, `/fs/usb1` and
  `/mnt/umass*`. If it finds nothing it does nothing, and `flash.sh` has to be started by hand (telnet).
- That `restart` starts a real unit again from the recovery system.

## Tests

```
cd car/menu && python3 -m unittest -v test_menu                       # Linux, gcc and mksh
cd pc && python3 -m unittest -v test_build_stick                      # script part: Linux and mksh
```
