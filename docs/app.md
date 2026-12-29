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

Copy the content of `out/stick` to an empty FAT32 stick. It contains BMW data from your unit: do not share it.
CFW is under the PolyForm Noncommercial License 1.0.0; its licence and notice are put on the stick. Nothing of CFW is in this repository.

| On the stick | |
|---|---|
| `copie_scr.sh` | started by the unit: our part for the recovery system (`car/stick/recovery.sh`), then CFW's installer |
| `CFW/` | CFW release, unchanged |
| `plugins/bootscreen/` | the app, `run.sh`, `flash.sh` |
| `packs/` | output of `pc/bootpack.py`, not more than 28 pictures |

## Use

1. **Charger connected, ignition on.** The app cannot keep the unit awake: neither CFW nor the firmware parts looked at offer a safe way.
2. Insert the stick when the unit is fully started. CFW installs itself and the app and restarts the unit once.
3. **Settings > Boot screen**, with the stick inserted. It reads the flash first (minutes) and shows the picture in it. Nothing starts before
   the page is opened for the first time after a start.
4. `Recovery test` first, once. It proves that a later interruption can be repaired. It leaves the unit in recovery mode until the original
   is restored, here or with the stick (next section).
5. `Choose a picture`, a picture, then `YES, write it now`. The same for `Restore the original picture`; that works without the stick after
   the first write.

A press without turning the knob never confirms: the HMI leaves the cursor on the same row number, or on the last row, and neither is `YES`.

The flasher is a process of its own (`run.sh`). Leaving the page or closing the app does not stop it, and the page shows it again.
A crash of the whole HMI restarts the unit (seen in the emulator within seconds; on the car inferred), and that ends the flasher like a
power failure: see "In the recovery system". The flasher runs with a lower priority than the HMI.
While it runs the page has no rows that do anything, `run.sh` refuses a second run, and so does the lock of `flash.sh`.
Then CFW's installer on the stick does nothing either, because it could restart the unit.
The message line at the top of the screen says `working. DO NOT SWITCH OFF`, or `RECOVERY MODE IS ON`, outside the page too. That needs an
HmiMain build that CFW knows (1123S does).

| | |
|---|---|
| ![page](images/app.png) | ![list](images/app-list.png) |
| ![confirmation](images/app-confirm.png) | ![running](images/app-running.png) |
| ![message line](images/app-message-line.png) | ![done](images/app-done.png) |
| ![recovery mode](images/app-recovery-mode.png) | |

Screenshots of the emulator with the fake flash described below.

## What the page says

| Exit code of `flash.sh` | Page |
|---|---|
| 0 | `DONE` (after writing), `Picture now: ...` |
| 1 | `REFUSED. Nothing was written` / `The unit starts normally` |
| 2 | `FAILED. The new picture is not there` / `The old or the original one is` / `The unit starts normally` |
| 3 | `RECOVERY MODE IS ON` / `Next start: the recovery system` / `To end: restore the original picture` |
| 4 | `DO NOT SWITCH OFF OR RESTART` / `Broken picture, recovery mode is off` / `Write the original back now (row below)` |
| 5 | `REFUSED. Nothing was written` / `NOT KNOWN if the unit starts normally` |
| any other, killed, not started | `NO RESULT from the flasher` / `State of the flash: NOT KNOWN` / `Do not switch off. Read the flash again` |

Below that is the reason, in the words of `flash.sh`. After 4 or no result only `Restore` and `Read the flash again` are offered.
If the flasher was killed, its lock stays and every further run is refused (5) until the lock file is deleted by hand
(telnet: `/dev/shmem/bootscreen.lock`) or the unit restarts. The app does not delete it: it cannot know that no part still writes.

## In the recovery system

There is no menu. Insert the same stick after the start and wait: if `flash.sh check` says "recovery mode" (3), the stick writes the
**original** picture back, switches recovery mode off and restarts the unit. In every other state it does nothing, and it never starts
CFW's installer there. This needs no further confirmation, the app says so before every write. Result: `packs/report.txt` on the stick.

## Emulator

`car/emulator/stage.sh` makes a copy of the stick for the emulated unit. Its `run.sh` points to `/mnt/hbuser/fakeflash`, ordinary files, with
`car/emulator/flashit.c` instead of the unit's `flashit`; that one refuses every path below `/dev`. The app is named "Boot screen EMULATOR" there.
The real `run.sh` clears all overrides of `flash.sh`, so nothing on the unit or the stick can point it anywhere else than `/dev/fs0`.

To try the part for the recovery system: decode `copie_scr.sh` (CFW `tools/encdec_sh.py`), set the two overrides of the staged `run.sh` in
place of its `unset` line, link anything to `/usr/HBproject/Bootloader`, run it with `ksh`.

## Proven and not proven

Emulator = the car's own HmiMain, `layermanager`, `ksh` and `cmp` (1123S Build 46) on emulated hardware.

| Proven | How |
|---|---|
| The stick script installs CFW and the app; the entry appears in Settings | emulator, decoded script started by hand |
| List, confirmation, writing, `DONE`, active picture, recovery test, restore | emulator, fake flash |
| The part for the recovery system finds the stick, restores, restarts | emulator, normal system with a marker file, fake flash |
| Every exit code, unknown codes, killed flasher, second start, app closed and opened, damaged state file, double press | `car/app/test_app.py`: real `bootscreen.c` and `run.sh`, fake `flash.sh` |
| `layermanager` draws `splash_wide.png` of all 25 NBT packs and stock, every pixel equal | emulator, `cic test splash` of bmw-cic-emulator (commit 2797bf7) |

![all packs drawn by layermanager](images/layermanager-all.png)

**If `layermanager` cannot load the picture, it ends, and nothing is drawn at all** (emulator, there because of a missing PNG codec; not tested on a
car). So a wrong picture is not a cosmetic problem. All packs have the PNG format of the original (8-bit RGB, not interlaced, only
IHDR, IDAT, IEND), and `pc/bootpack.py` allows no other.

Not proven:

- Anything on hardware, including the message line, the run time and whether the unit stays awake long enough.
- A start from the changed flash: boot loader and unpacking of the changed image. The layermanager test takes the picture out of the pack.
- `splash_narrow.png` (800x480): only decoded on the PC, never drawn by `layermanager`.
- That the unit's own launcher starts the script, in either system. The changed script is 2 KB longer than CFW's.
- Where the recovery system mounts the stick. The script looks in `/fs/usb0`, `/fs/usb1` and `/mnt/umass*`. If it finds nothing it does
  nothing, and `flash.sh` has to be started by hand (telnet).
- Really writing flash from the app: the fake `flashit` works on a file. The real one was run with `flash.sh` alone (flasher.md).

## Tests

```
cd car/app && CFW=/path/to/cfw python3 -m unittest -v test_app        # Linux, gcc and mksh
cd pc && python3 -m unittest -v test_build_stick                      # recovery part: Linux and mksh
```
