# cic-bootscreen

Replaces the boot picture of a BMW CIC HIGH head unit. A PC tool builds the pictures from your own flash backup, and an app on the unit
writes them and restores the original.

> **Never run on a real unit. It can brick the unit.** All evidence comes from tests on the PC and in an emulator.

![BMW M picture drawn by the car's layermanager in the emulator](docs/images/layermanager-bmw-m.png)

| | |
|---|---|
| ![Page](docs/images/app.png) | ![List of pictures](docs/images/app-list.png) |
| ![Confirmation](docs/images/app-confirm.png) | ![Writing](docs/images/app-running.png) |

Screenshots from the emulator, with a fake flash. [More screenshots](docs/app.md#use).

## Risk

The picture is inside the boot image in the flash. If that part is half written and the unit starts from it, the unit will probably
hang or restart again and again. It does not switch to its recovery system by itself in that case.

So the flasher first erases the FPGA sector. From then on a start should lead to BMW's recovery system. It puts that sector back only when the
new picture has been compared with the flash. If power fails in between, the stick should restore the original from the recovery system.

**If the recovery system does not start either**, the stick, telnet and E-Sys cannot help. Only the serial console or a chip programmer is
left. Both are untested.

One case has no protection: the last comparison finds a broken picture, and the FPGA sector cannot be erased again. The original is then
written without recovery mode, and a power loss at that moment can brick the unit.

Not proven:

- Anything on a real unit, on any firmware version.
- A start from a changed boot image. It was not tried in the emulator either.
- The real recovery system: that it starts, that it runs the stick, and that E-Sys or telnet work there.
- That a real unit starts the script on the stick, also in the normal system.
- `splash_narrow` (800x480): never drawn. Only `splash_wide` (1280x480) was, in the emulator.
- That the flash sectors are not write protected.

If the unit's `layermanager` cannot load the picture, it ends and draws nothing at all (seen in the emulator). The PC tool therefore only
writes PNGs in the format of the original.

Details: [app](docs/app.md#proven-and-not-proven), [flasher](docs/flasher.md#not-proven).

**Do not edit `/etc` or swap the splash by hand on the running unit.** The SpoolStreet thread "A word of caution...." (CIC Development, 2017)
reports a bricked CIC after symlinking the splash and `chmod` on `/etc`. The cause was not proven.

## Before the first test

- Make a fresh dump of the whole flash (`/dev/fs0`, 128 MiB), before the boot picture is changed for the first time. Keep it. This project has
  no tool for that.
- Save FA, SVT, CAFD and FSC with your BMW tools, and have E-Sys ready with the firmware for your unit.
- Connect a charger and keep the ignition on. **The app cannot keep the unit awake.**

## What you need

- A CIC HIGH with `REMOTE_HMI=aktiv` coded. CFW shows no menus without it.
- On the PC: Python 3 (tested with 3.12 and 3.13).
- [CFW](https://github.com/josemalm32/cic-plugin-framework) 0.12.0: the source and `CFW-0.12.0-usb.zip` from its releases.
- To build the app: Linux or WSL, Docker, the QNX 6.3.2 SDK and the Docker image `bmw-cic-sh4-sdk:qnx632`.
- An empty FAT32 USB stick.

## Build the packs

```
python -m pip install -r pc/requirements.txt
python pc/bootpack.py FS0.IMG out/packs my-picture.png path/to/nbt/images
```

`FS0.IMG` is the dump of **your** unit. Any picture works; it is scaled and centred on black. A folder means all NBT `eva_splash_*.png` files in
it. The result is `out/packs/stock` (the original), `out/packs/unit` (only for comparing) and one pack per picture. At least one picture
is needed besides `stock`, and at most 28 fit in the app. Format: [docs/pack-format.md](docs/pack-format.md).

## Build the stick

```
CFW=/path/to/cfw SDK=/path/to/qnx632-sdk sh car/app/build.sh
python pc/build_stick.py --cfw /path/to/cfw --release CFW-0.12.0-usb.zip --packs out/packs out/stick
```

Copy the content of `out/stick` to the stick. Packs and stick contain BMW data from your unit: do not share them.

## Install

Insert the stick when the unit has fully started. It should install CFW and the app and restart the unit once. Then open
**Settings > Boot screen** with the stick inserted. The app first reads the flash, which takes some minutes.

## Do the recovery test first

It erases only the FPGA sector, not the picture. The risk is that the unit stays in the recovery system. Have another way in ready:
telnet to the recovery system, or E-Sys with the firmware.

1. Choose `Recovery test` and confirm. The page must say `RECOVERY MODE IS ON`.
2. Restart the unit, then insert the same stick and wait. There is no menu.
3. The stick should write the original picture back and restart the unit.

**Passed** only if the last lines of `recovery.txt` on the stick are `apply stock: 0 ...` and `restarting`, **and** the unit starts normally again.
If there is no `recovery.txt`, the script did not start or did not find the stick: not passed. `Restore the original picture` in the app also
ends recovery mode, but it does not prove that the recovery works.

Do not write a picture if the test has not passed.

## Write and restore

- `Choose a picture`, choose one, then `YES, write it now`. Wait for `DONE`, then restart the unit.
- `Restore the original picture` works the same way. After the first write it also works without the stick.

Removing the app or CFW does not bring the original picture back. Restore it first: [Remove the app](docs/app.md#remove-the-app).

## Rules

- **Follow the page.** `DO NOT SWITCH OFF OR RESTART` means exactly that. What each message means:
  [docs/app.md](docs/app.md#what-the-page-says).
- **Do not use `Settings > CFW` or another CFW stick** while the flasher runs or a warning shows. They can restart the unit.
- **Never have this stick inserted while E-Sys programs the unit.** It could write to the flash and restart the unit in the middle of the
  programming. If it was inserted, remove it and restart the unit before you use E-Sys.
- **If the flasher was killed**, its lock stays and every new run is refused. Do not restart if it was writing. Delete
  `/dev/shmem/bootscreen.lock` over telnet, then restore the original. Without telnet only a restart with the stick is left, which is untested.
- **After a repair with E-Sys**, the file `/mnt/hbuser/bootscreen/writing` can be left over. The stick then installs nothing and does not say
  why. Delete the file once the unit starts normally.

## How it works

| Part | |
|---|---|
| `pc/bootpack.py` | puts the picture into a copy of the boot image; only 0x680000-0x73ffff of the flash changes |
| `car/flash.sh` | compares the flash with your backup, saves the original, writes, compares: [docs/flasher.md](docs/flasher.md) |
| `car/app/` | the page in Settings, starts `flash.sh` as its own process: [docs/app.md](docs/app.md) |
| `car/stick/recovery.sh` | restores the original in the recovery system |
| `pc/build_stick.py` | puts CFW, app and packs together |

The boot code behind this: [docs/research-flash.md](docs/research-flash.md).

PC tests: `python -m unittest discover -s pc`. Set `CIC_FS0` (and `CIC_NBT`) to include your real backup and pictures. Tests for the unit's
part: [flasher](docs/flasher.md#tests), [app](docs/app.md#tests).

## License

[PolyForm Noncommercial 1.0.0](LICENSE), see also [NOTICE](NOTICE). Not affiliated with BMW.
