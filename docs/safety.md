# Risk, recovery test and rules

**It can brick the unit.** Read all of this before the first try. Everything seen on a car was seen on **one** F25 (1123S Build 46,
2026-12-30):

- the recovery test passed,
- a picture (`bmw-m-1280x480`) was written from the menu and ended with `DONE`,
- `Restart the unit` restarted it at once, and it started with the new picture,
- inserted again, the stick showed `Picture now: bmw-m-1280x480`. Reading took about 7 minutes.

**Not yet run on a car:** restoring the original picture (the same steps as a write; passed in the emulator and PC tests), and the stick
writing the flash from the recovery system. The car ran the code before v0.1.0; what v0.1.0 changes ([CHANGELOG](../CHANGELOG.md)) has run
on the PC only.

## Risk

The picture is inside the boot image in the flash. If that part is half written and the unit starts from it, the unit will probably
hang or restart again and again. It does not switch to its recovery system by itself in that case.

So the flasher first clears the FPGA sector's tag and erases that sector. From then on a start should lead to BMW's recovery system. It puts that sector back only when the
new picture has been compared with the flash. The tag is cleared before every erase of that sector and written last, so it never stands in front of a half erased or half written one.
If power fails in between: start the unit, insert the stick, and it should restore the original
from the recovery system. A stick that is already inserted at the start is not run (BMW's
launcher ignores the first seconds, read from its code): pull it and insert it again.

**If the recovery system does not start either**, the stick, telnet and E-Sys cannot help. Only the serial console or a chip programmer is
left. Both are untested.

**E-Sys is not a simple way back.** It must also program the software unit of the FPGA, not only units that differ. BMW's programming marks the
FPGA sector with 4 zero bytes and later restores them from the rest of the sector. After our full erase there is no rest, so
E-Sys without the FPGA unit may finish and leave the unit in the recovery system. This is inferred from BMW's code, never tested:
[details](research-flash.md#4-writing-flash-on-a-running-unit).

In rare repair cases the original picture is written without recovery mode, and a power loss at that moment can brick the unit:

- The last comparison finds a broken picture, and the FPGA sector cannot be erased again.
- The picture is already broken with recovery mode off, and the recovery system in the flash differs from your backup.
- The picture is already broken with recovery mode off, the recovery system is fine, but the FPGA sector cannot be erased.

Not proven:

- Anything on another unit than that one, or on another firmware version than 1123S Build 46.
- Restoring the original on a car.
- That a partly erased or partly written FPGA sector also leads to the recovery system. If it does not, a power loss at that moment can
  brick the unit.
- That the stick can write the flash in the real recovery system, and that E-Sys or telnet work there.
- `splash_narrow` (800x480): never drawn. Only `splash_wide` (1280x480) was, in the emulator and on the car.
- That the flash sectors of another unit are not write protected.

If the unit's `layermanager` cannot load the picture, it ends and draws nothing at all (seen in the emulator). The PC tool therefore only
writes PNGs in the format of the original.

Details: [menu](menu.md#proven-and-not-proven), [flasher](flasher.md#not-proven).

**Do not edit `/etc` or swap the splash by hand on the running unit.** The SpoolStreet thread
["A word of caution...."](https://spoolstreet.com/threads/a-word-of-caution.2083/) (CIC Development, 2017)
reports a bricked CIC after symlinking the splash and `chmod` on `/etc`. The cause was not proven.

## Before the first test

- Make a fresh dump of the whole flash (`/dev/fs0`, 128 MiB), before the boot picture is changed for the first time. Keep it. This project has
  no tool for that.
- Save FA, SVT, CAFD and FSC with your BMW tools. Have E-Sys ready with the firmware for your unit, **including the software unit of the
  FPGA**.
- Have a telnet connection to the unit that works in the normal system. Whether it works in the recovery system is not known.
- Connect a charger and keep the ignition on. **The menu cannot keep the unit awake.**

## Do the recovery test first

It clears only the 4-byte tag of the FPGA sector, not the picture, as BMW's own programming does.

What the one run on a real unit showed (F25, 2026-12-30): the unit started the recovery system (screen `Bootloader`), the stick ran there,
and BMW's code had put the tag back before the stick had to. The stick's restart did not show: the screen stayed black, and holding the
volume knob did nothing. Locking the car for 20 minutes brought the normal system back. So, if the screen is still black 30 minutes after
inserting the stick: pull it, read `recovery.txt` on a PC, then switch off and lock the car for 20 minutes. Not shown by that run: the stick
writing the flash in the recovery system.

Run by someone else, in an emulator only: isaacrivas10 ran the stick of `c03e32a` with BMW's recovery system from their own dump on an
emulated flash chip ([issue #1](https://github.com/klappstuhlpy/cic-bootscreen/issues/1)). The stick ended well after a recovery test with
the tag already back (wake-up reason 10), after one with the tag still cleared (reason 1: it wrote the FPGA sector back), and after a picture
write cut off at one point (it wrote the original picture and the FPGA sector). With reasons 5, 10 and 42 BMW's code puts a cleared tag back,
with reason 1 it does not, and with reason 10 it did not repair a fully erased sector. Some of the unit's hardware was a stand-in there.

Still, on another unit:

- **If it does not start**, only the serial console or a chip programmer is left. Both are untested.
- If it starts but does not run the stick, telnet or E-Sys **with the FPGA unit** may help. Have both ready before the test.

BMW's start script of the recovery system also changes files on every start: it renames or deletes some `/mnt/logistics/*.bst` and deletes
`/mnt/hbdata/IBA/swe1/*.zip`.

1. Choose `Recovery test` and confirm. The menu must say `RECOVERY MODE IS ON`.
2. `Restart the unit` in the menu, wait 2 to 3 minutes, so that BMW's system has finished whatever it writes, then insert the same stick (if it is still in: pull it and insert it again) and wait. There is no menu.
3. The stick restarts the unit. If BMW's system has not put the tag back by itself, the stick first writes the FPGA sector back. The picture is not touched.

Before you use E-Sys after a test in which the stick did not run: start the normal system and insert the stick once, so that the menu
reads the flash. That removes the test's mark.

If the stick seems to do nothing, restart the unit once before you do anything else: if BMW's system has put the tag back, the normal
system starts. A repair by BMW's code can unmount the flash file system from which the unit's script launcher runs the stick.

In the emulator BMW's recovery system did not put the tag back by itself: without the stick (or telnet, or the serial console) the unit
stays in recovery mode. On a real unit it may (docs/research-flash.md, section 4).

### Try the serial console first

With a 3.3 V serial adapter on the board (57600 8N1) the boot loader can start the recovery system without anything being written by this
project: hold RX low at power-on, release it within 10 seconds, press Enter at `=>`, type `boot 6dc0000`. A power cycle starts the normal
system again. Seen in the emulator only. Do not use `memperf`, `memtest`, `go`, `bios`, `download`, `zmodem`, `diag_p1j` or `rsupdate`.
The recovery system itself writes a little (its settings partition, `/mnt/logistics`) and deletes old zip files on the hard disk.

**Passed** only if the last line of `recovery.txt` on the stick is `restarting` (before it: `recovery test: ...` or `untest: 0 ...`), **and** the unit starts normally again.
If there is no `recovery.txt`, the script did not start or did not find the stick: not passed. `Restore the original picture` in the menu also
ends recovery mode, but it does not prove that the recovery works.

By hand over telnet, if the script does not start (`<stick>` = where the recovery system mounts the stick, which is not known; try `/fs/usb0` and
`/mnt/umass*`):

```
ksh <stick>/BOOTSCREEN/flash.sh <stick>/packs apply stock yes
```

Restart the unit only when the last line starts with `OK:`. The recovery system has no `shutdown` command (file list of its image). The script on
the stick restarts the unit with the small program `BOOTSCREEN/restart`. The same by hand, also untested there:

```
cp <stick>/BOOTSCREEN/restart /dev/shmem/restart
chmod 755 /dev/shmem/restart
/dev/shmem/restart
```

Do not write a picture if the test has not passed.

When the stick ends a test in the recovery system, it leaves `/mnt/hbuser/bootscreen/recovery-ok` on the unit. Without that file the page
that asks before a picture is written says `Recovery NOT TESTED on this unit`. It is a warning only: you can still confirm. A test that was
only started, without the stick running in the recovery system, does not count. A test passed with a stick from before v0.1.0 left no file:
run the test again.

## Rules

- **Follow the screen.** `DO NOT SWITCH OFF OR RESTART` means exactly that. What each message means:
  [menu.md](menu.md#what-the-menu-says).
- **Do not insert another stick** (CarPlay, Android Auto, map updates) while the flasher runs or a warning shows. Such sticks can restart the
  unit.
- **Never have this stick inserted while E-Sys programs the unit.** It could write to the flash and restart the unit in the middle of the
  programming.
- **If the stick was inserted in the recovery system**, do not cut the power. Wait until the unit restarts by itself or `recovery.txt` on the
  stick shows the result. If you pulled the stick early, the script may still be writing: give it time (15 minutes or more, the real time is not
  known) before you restart. Restart the unit before you use E-Sys.
- **If the flasher was killed**, its lock stays and every new run is refused. Do not restart if it was writing. Over telnet, check with
  `pidin arg` that no `flashit` and no `flash.sh` is running, delete `/dev/shmem/bootscreen.lock`, then restore the original. Without telnet only
  a restart with the stick is left, which is untested.
- **After a repair with E-Sys**, the file `/mnt/hbuser/bootscreen/writing` can be left over. The menu then does not restart the unit. Once the unit
  starts normally, `Read the flash again` removes the file if the picture is complete and known. Otherwise delete it over telnet.
