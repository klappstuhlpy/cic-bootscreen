# Bootscreen Swap

Boot picture changer for the BMW CIC HIGH, from a USB stick: NBT pictures or any picture of your own. No plugin framework, no coding. Plug in the
stick, and its own menu comes up on the screen. Turn the iDrive knob to choose, press to confirm. Nothing is written without your choice
and a confirmation. One exception, which you agree to with every confirmation: if the unit was interrupted and starts its recovery system, the
stick writes the **original** picture back by itself.

![Menu of the stick](docs/images/menu.png)

> **Danger: this can brick the unit.** It writes to the flash that the unit starts from. If the power fails or something goes wrong while it
> writes, the unit may not start any more. If the recovery system does not start either, only the serial console or a chip programmer is
> left. Read [Risk, recovery test and rules](docs/safety.md) first, connect a charger, and do the recovery test before you write a picture.
>
> **Tested on one car only** (one F25). Restoring the original and the repair from the recovery system have **not yet run on a car**.

## Supported cars

| Car | Unit | Software | Status |
|---|---|---|---|
| BMW X3 F25 | CIC HIGH | 1123S Build 46 (HMI B1107-501-1123S) | **one car**, 2026-12-30: recovery test passed, a picture was written and the unit started with it. Restore and recovery repair not yet run |
| everything else | | | not tested |

In every case the pictures must be packed from a flash dump of **that same unit**. If the flash differs from
that dump, nothing is written.
What was tested, and how: [docs/review.md](docs/review.md).

There is no ready-made download: the pictures are packed on your PC, from the flash backup of **your** unit. They contain BMW data, do not share them.

## Features

- A menu with your pictures. The one that is in the flash is marked.
- Compares the flash with your backup first. Does not write if anything is different.
- Saves the original, writes, compares, and shows the steps while it works.
- Restores the original picture (PC tests and emulator; not yet run on a car).
- Greys out pictures made for another screen size, going by the `-WIDTHxHEIGHT` at the end of the name.
- If power fails while it writes, the unit should start its recovery system, and the same stick should restore the original there. Do not rely on
  it blindly: run the recovery test in the menu first. It checks only that the recovery system starts and restores,
  not every way a write can be interrupted.

![BMW M picture drawn by the car's layermanager in the emulator](docs/images/layermanager-bmw-m.png)

*A boot picture, drawn by the car's own program in the emulator.*

## Make the stick

You need a CIC HIGH, a dump of its whole flash (`/dev/fs0`, 128 MiB), Python 3 (tested with 3.12 and 3.13), and an empty FAT32 USB stick. To build the
menu: Linux or WSL, Docker, the QNX 6.3.2 SDK and the Docker image `bmw-cic-sh4-sdk:qnx632`. This project has no tool that makes the dump.

1. Pack the pictures:

   ```
   python -m pip install -r pc/requirements.txt
   python pc/bootpack.py FS0.IMG out/packs
   ```

   This builds every original NBT boot picture in `bootscreens/nbt` (BMW's artwork, see [NOTICE](NOTICE)) and names each one itself. To build
   only your own pictures, add them after `out/packs`, and also `bootscreens/nbt` if you want the originals too.

   `FS0.IMG` is the dump of **your** unit. Any picture works; it is scaled and centred on black. A folder means all NBT `eva_splash_*.png` files
   in it. You need at least one picture, and at most 28 fit in the menu. Format: [docs/pack-format.md](docs/pack-format.md).
2. Build the menu, in Linux or WSL:

   ```
   SDK=/path/to/qnx632-sdk sh car/menu/build.sh
   ```
3. Put everything together. The folder `out/stick` must be empty or missing:

   ```
   python pc/build_stick.py --packs out/packs out/stick
   ```
4. Copy the content of `out/stick` (`copie_scr.sh`, `BOOTSCREEN` and `packs`) to the root of the stick.

## Install a picture

**First time: do the [recovery test](docs/safety.md#do-the-recovery-test-first) before you write a picture**, and prepare what is listed
[there](docs/safety.md#before-the-first-test).

1. Connect a charger, keep the ignition on, and wait until the CIC is fully up. The menu cannot keep the unit awake.
2. Plug in the stick. The menu comes up and first reads the flash. This takes some minutes (about 7 was seen on the car), nothing is written.
3. `Choose a picture`, choose one, then turn to `YES, write it now`, wait a second and press.
4. Wait for `DONE`. **Do not switch off, do not restart, leave the stick in.**
5. `Restart the unit`.

| | |
|---|---|
| ![List of pictures](docs/images/menu-list.png) | ![Confirmation](docs/images/menu-confirm.png) |
| ![Writing](docs/images/menu-running.png) | ![Done](docs/images/menu-done.png) |
| ![Recovery test](docs/images/menu-recovery-test.png) | ![Recovery mode is on](docs/images/menu-recovery-mode.png) |

*The menu in the emulator, 1280x480. Last row: the recovery test.*

**Follow the screen.** While it says `DO NOT SWITCH OFF OR RESTART`, do exactly that, and do not plug in another stick. What each message
means: [docs/menu.md](docs/menu.md#what-the-menu-says). **Never have this stick inserted while E-Sys programs the unit.**

If the menu cannot read the knob, it only shows the state. `Close` ends the menu; pull the stick and plug it in again to come back.

## Get the original back

Plug in the stick, `Restore the original picture`, `YES, write it now`, wait for `DONE`, restart. Pulling the stick alone does not bring it back.

The saved originals stay in `/mnt/hbuser/bootscreen` on the unit (about 40 MB). Delete them only when the original picture is in the flash.

## Logs

On the stick: `menu.txt` (the menu, written when it ends), `packs/report.txt` (the last run of the flasher) and `recovery.txt` (only in the recovery
system). No menu and no `menu.txt`: the unit did not start the script. If something goes wrong, open an [issue](../../issues) with these files, your car
and the CIC software version. Do not attach anything else from `packs`.

## Repository layout

| Path | What it is |
|---|---|
| `pc/bootpack.py` | makes the packs: puts a picture into a copy of the boot image. Only 0x680000-0x73ffff of the flash changes |
| `pc/build_stick.py` | puts menu, flasher and packs together |
| `car/stick/stick.sh` | `copie_scr.sh` in plain text: shows the menu, or restores the original in the recovery system |
| `car/menu/` | the menu: [docs/menu.md](docs/menu.md) |
| `car/flash.sh` | the flasher: checks, backup, write, compare, restore: [docs/flasher.md](docs/flasher.md) |
| `car/emulator/` | the fake flash for the emulator |
| [docs/](docs/README.md) | index of all documents. Overview: [how it works](docs/how-it-works.md). For reviewers: [review](docs/review.md) |

PC tests: `python -m unittest discover -s pc`. Set `CIC_FS0` (and `CIC_NBT`) to include your real backup and pictures. Tests for the unit's
part: [flasher](docs/flasher.md#tests), [menu](docs/menu.md#tests).

## Credits

Made by [klappstuhlpy](https://github.com/klappstuhlpy).

This project uses or builds on the work of others. None of them endorses it.

- [isaacrivas10](https://github.com/isaacrivas10): reviewed the recovery design and found how to make it safer
  ([issue #1](https://github.com/klappstuhlpy/cic-bootscreen/issues/1)). Also
  [bmw-cic-emulator](https://github.com/isaacrivas10/bmw-cic-emulator), used for the emulator tests.
- jmalm ([josemalm32](https://github.com/josemalm32)) and scrypt_tokens: instmenu, the install menu of the CarPlay stick. The menu here is built
  from it. Also josemalm32's [AAPlugin](https://github.com/josemalm32/bmw-cic-androidauto): the screen code in instmenu, the encoding of the start
  script and the way to restart the unit.
- [python-lzo](https://pypi.org/project/python-lzo/) (GPL-2.0): unpacks and packs the boot image, only on the PC.
- rhodesman on SpoolStreet, for the warning in the thread [A word of caution....](https://spoolstreet.com/threads/a-word-of-caution.2083/).

## Disclaimer

Use at your own risk. Not affiliated with or endorsed by BMW. "BMW", "CIC" and "NBT" are used only to describe what the software works with.

## License

[PolyForm Noncommercial 1.0.0](LICENSE), see also [NOTICE](NOTICE). The pictures belong to their owners.
