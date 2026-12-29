# App and USB stick

**Never run on a real unit.** Everything below was run in the emulator or on the PC only, see "Proven and not proven".

The app is a [CFW](https://github.com/josemalm32) app (`type=native`, needs CFW 0.12). It lists the packs on the stick and starts `flash.sh`
([flasher.md](flasher.md)). It has no flash logic of its own.

## Build the stick

Needs a CFW checkout, the CFW release ZIP of the same version, the QNX 6.3.2 SDK (Docker image `bmw-cic-sh4-sdk:qnx632`) and your packs (README).

```
CFW=/path/to/cfw SDK=/path/to/qnx632-sdk sh car/app/build.sh                              # Linux/WSL: out/bootscreen.so
python pc/build_stick.py --cfw /path/to/cfw --release CFW-0.12.0-usb.zip --packs out/packs out/stick
```

The CFW checkout and the ZIP must have the same version. Every build gives the app a higher version (`0.1.<date>.<time>`, UTC), because CFW
only replaces an installed app by a higher one: a newly built stick therefore updates app and `flash.sh`, and restarts the unit once.

Copy the content of `out/stick` to an empty FAT32 stick. It contains BMW data from your unit: do not share it.
CFW is under the PolyForm Noncommercial License 1.0.0; its licence and notice are put on the stick. Nothing of CFW is in this repository.

| On the stick | |
|---|---|
| `copie_scr.sh` | started by the unit: our part for the recovery system (`car/stick/recovery.sh`), then CFW's installer |
| `CFW/` | CFW release, unchanged |
| `installer.txt` | only if CFW's installer was not started: the reason, one line each time |
| `plugins/bootscreen/` | the app, `run.sh`, `flash.sh` |
| `packs/` | output of `pc/bootpack.py`, not more than 28 pictures |

## Use

1. **Charger connected, ignition on.** The app cannot keep the unit awake: neither CFW nor the firmware parts looked at offer a safe way.
2. Insert the stick when the unit is fully started. CFW installs itself and the app and restarts the unit once.
3. **Settings > Boot screen**, with the stick inserted. It reads the flash first (minutes) and shows the picture in it. Nothing starts before
   the page is opened for the first time after a start.
4. `Recovery test` first, once, **with other ways in ready: telnet, and E-Sys with the firmware including the FPGA unit** (README, Risk). It is untested
   that the unit starts the recovery system and that the stick works there. If it does not start, only the serial console or a chip
   programmer is left, also untested. The test erases the FPGA sector and leaves the unit in recovery mode.
   Then restart the unit, insert the stick (if it is still in: pull it and insert it again), wait. **Only if the original is written and the unit starts normally again, the test is
   passed.** `Restore the original picture` in the app also ends recovery mode, but proves nothing about a later interruption. The test
   always ends with the original picture.
5. `Choose a picture`, a picture, then `YES, write it now`. The same for `Restore the original picture`; that works without the stick after
   the first write.

A press without turning the knob never confirms: the HMI leaves the cursor on the same row number, or on the last row, and neither is `YES`.

The flasher is a process of its own (`run.sh`). Leaving the page or closing the app does not stop it, and the page shows it again.
A crash of the whole HMI restarts the unit (seen in the emulator within seconds; on the car inferred), and that ends the flasher like a
power failure: see "In the recovery system". The flasher runs with a lower priority than the HMI.
While it runs the page has no rows that do anything, `run.sh` refuses a second run, and so does the lock of `flash.sh`.

CFW's installer restarts the unit when it has changed something. The script on **this** stick therefore does not start it while the flasher
runs, after the flasher was killed, as long as a half written picture is known (`/mnt/hbuser/bootscreen/writing`), and while the last
result is a warning: exit code 4, 5 after an earlier warning, or an unknown one. It writes the reason to `installer.txt` on the stick.
After 3 the installer does run: a restart then is what the page asks for. It also runs after 5 without an earlier warning, although the page then says `DO NOT SWITCH OFF OR RESTART`. So do not insert a newly built stick while a warning shows.
`writing` can be left over after a repair with E-Sys: delete it over telnet. `Read the flash again` also removes it, if the
picture is complete and known.
The other way round, nothing is written while the installer runs. A CFW stick without our part, and `Settings > CFW`, know nothing of
this: do not use them while the page or the message line warns.

The message line at the top of the screen says `working. DO NOT SWITCH OFF`, or `RECOVERY MODE IS ON`, outside the page too. That needs an
HmiMain build that CFW knows (1123S does). After a change of the page the HMI can hide the line for some seconds.

| | |
|---|---|
| ![page](images/app.png) | ![list](images/app-list.png) |
| ![confirmation](images/app-confirm.png) | ![running](images/app-running.png) |
| ![message line](images/app-message-line.png) | ![done](images/app-done.png) |
| ![recovery mode](images/app-recovery-mode.png) | ![refused after the flasher was killed](images/app-refused.png) |
| ![recovery test](images/app-recovery-test.png) | |

Screenshots of the emulator with the fake flash described below. The help texts on the two confirmation pages were changed a little after that.

## What the page says

| Exit code of `flash.sh` | Page |
|---|---|
| 0 | `DONE` (after writing), `Picture now: ...` |
| 1 | `REFUSED. Nothing was written` / `The unit starts normally` |
| 2 | `FAILED. The new picture is not there` / `The old or the original one is` / `The unit starts normally` |
| 3 | `RECOVERY MODE IS ON` / `Next start: the recovery system` / `To end: restore the original picture` |
| 4 | `DO NOT SWITCH OFF OR RESTART` / `Broken picture, recovery mode is off` / `Write the original back now (row below)` |
| 5 | `DO NOT SWITCH OFF OR RESTART` / `REFUSED. Nothing was written` / `NOT KNOWN if the unit starts normally` |
| 5 after 3 | `REFUSED. RECOVERY MODE IS STILL ON` / `Next start: the recovery system` |
| 5 after 4 | like 5, with `The picture is still broken` |
| any other, killed, not started | `NO RESULT from the flasher` / `State of the flash: NOT KNOWN` / `Do not switch off. Read the flash again` |

Below that is the reason, in the words of `flash.sh`. After 4 or no result only `Restore` and `Read the flash again` are offered.
A warning (3, 4, 5, no result) stays on the page and in the message line until a run ends with 0, 1 or 2. Another 5 does not end it, nor does
opening the app again; `run.sh` keeps it in `/dev/shmem/bootscreen.state`. Only removing the app takes the message line away.
If the flasher was killed, its lock stays and every further run is refused (5) until the lock file is deleted by hand
(telnet: `/dev/shmem/bootscreen.lock`, only if `pidin arg` shows no `flashit` and no `flash.sh`) or the unit restarts. The app does not delete it: it cannot know that no part still writes.
If it was killed while writing, do not restart: delete the lock, then restore. Without telnet only a restart is left, then
the way of the next section, which is untested. If nothing but reading was started since the unit was
switched on, a restart is no new risk: the unit has already started once with what is in the flash.

## In the recovery system

**Untested on hardware**: neither that the unit starts the script there, nor where it mounts the stick.

There is no menu. Insert the same stick after the start and wait. A stick that is already inserted at the start is not run (so says CFW's
installer), so after a power failure pull it and insert it again. What happens then: if `flash.sh check` says "recovery mode" (3), the stick should write the
**original** picture back, switch recovery mode off and restart the unit. In every other state it does nothing, and it never starts
CFW's installer there. This needs no further confirmation, the app says so before every write.
Result: `recovery.txt` (each step, added at the end) and `packs/report.txt` on the stick. No `recovery.txt` = the script did not start or did not
find the stick. Then only telnet is left, `flash.sh` by hand as in the README, or E-Sys with the FPGA unit. Do not cut the power before the unit
restarts by itself or `recovery.txt` shows the result.

**Never have this stick inserted while E-Sys programs the unit.** BMW's programming uses the same recovery system, and the script
could write to the flash and restart the unit in the middle of it. The script does nothing if only the first 4 bytes of the FPGA sector are zero and the
rest is intact, because that is how BMW's programming marks it (inferred, research-flash.md section 4). It does not recognise any later
moment of the programming for sure. Once inserted: wait for the result, or remove the stick **and restart the unit** before you use E-Sys.

## Remove the app

1. `Restore the original picture` and wait for `DONE`. **Removing the app or CFW does not bring the original picture back.**
2. The app: `Settings > CFW > Install and manage apps`. It does not come back with the next stick, only from that menu.
3. CFW: an empty file `CFW/uninstall` on the stick (and `CFW/uninstall_apps` to delete the apps too), insert it. This restarts the unit.
4. `/mnt/hbuser/bootscreen` (about 40 MB, the saved originals) stays. Delete it by hand, and only when the original is in the flash.

## Emulator

`car/emulator/stage.sh` makes a copy of the stick for the emulated unit. Its `run.sh` points to `/mnt/hbuser/fakeflash`, ordinary files, with
`car/emulator/flashit.c` instead of the unit's `flashit`; that one refuses every path below `/dev`. The app is named "Boot screen EMULATOR" there.
The copy has no `copie_scr.sh`: in a recovery system that would work on the real `/dev/fs0`.
The real `run.sh` clears all overrides of `flash.sh`, so nothing on the unit or the stick can point it anywhere else than `/dev/fs0`.

To try the part for the recovery system: decode `copie_scr.sh` of the real stick (CFW `tools/encdec_sh.py`), set the two overrides of the staged `run.sh` in
place of its `unset` line, link anything to `/usr/HBproject/Bootloader`, run it with `ksh`.

## Proven and not proven

Emulator = the car's own HmiMain, `layermanager`, `ksh` and `cmp` (1123S Build 46) on emulated hardware.

| Proven | How |
|---|---|
| The stick script installs CFW and the app; the entry appears in Settings | emulator, decoded script started by hand |
| List, confirmation, writing, `DONE`, active picture, recovery test, restore | emulator, fake flash |
| The part for the recovery system finds the stick, restores, restarts | emulator, normal system with a marker file, fake flash half written by a killed run |
| The warning stays after a flasher killed while writing and a refused new run (5); nothing is written while the installer runs | emulator, fake flash; `test_app.py` |
| The stick script does not start CFW's installer: lock, `writing`, run without end | emulator, decoded script; `pc/test_build_stick.py` |
| The same after exit codes 4, 255, and 5 after a warning; the recovery part does nothing if only the 4 bytes are zero | `recovery.sh` with the car's `ksh` and `cmp` in the emulator, made-up flash files; `pc/test_build_stick.py` |
| CFW's version comparison accepts the build numbers | emulator, CFW's function `newer` alone |
| Every exit code, unknown codes, killed flasher, second start, app closed and opened, damaged state file, double press, warnings that stay, installer running | `car/app/test_app.py`: real `bootscreen.c` and `run.sh`, fake `flash.sh` |
| `layermanager` draws `splash_wide.png` of all 25 NBT packs and stock, every pixel equal | emulator, `cic test splash` of bmw-cic-emulator (commit 2797bf7) |

![all packs drawn by layermanager](images/layermanager-all.png)

**If `layermanager` cannot load the picture, it ends, and nothing is drawn at all** (emulator, there because of a missing PNG codec; not tested on a
car). So a wrong picture is not a cosmetic problem. All packs have the PNG format of the original (8-bit RGB, not interlaced, only
IHDR, IDAT, IEND), and `pc/bootpack.py` allows no other.

Not proven:

- Anything on hardware, including the message line, the run time and whether the unit stays awake long enough.
- A start from the changed flash: boot loader and unpacking of the changed image. The layermanager test takes the picture out of the pack.
- `splash_narrow.png` (800x480): only decoded on the PC, never drawn by `layermanager`.
- That the unit's own launcher starts the script, in either system. The changed script is 3 KB longer than CFW's.
- Where the recovery system mounts the stick. The script looks in `/fs/usb0`, `/fs/usb1` and `/mnt/umass*`. If it finds nothing it does
  nothing, and `flash.sh` has to be started by hand (telnet).
- An update of the installed app from a newer stick as a whole.
- Really writing flash from the app: the fake `flashit` works on a file. The real one was run with `flash.sh` alone (flasher.md).

## Tests

```
cd car/app && CFW=/path/to/cfw python3 -m unittest -v test_app        # Linux, gcc and mksh
cd pc && python3 -m unittest -v test_build_stick                      # recovery part: Linux and mksh
```
