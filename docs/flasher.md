# Flasher (`car/flash.sh`)

Runs on the unit under `/bin/ksh`. On a real unit `check`, the recovery test and one `apply` have run (one F25, 2026-12-30). `apply stock` has not. Input: packs from `pc/bootpack.py` (`pack-format.md`).

```
ksh flash.sh PACKS check            read only: state of the FPGA sector, picture in the flash
ksh flash.sh PACKS apply NAME yes   write a pack; NAME stock = restore the original
ksh flash.sh PACKS untest yes       end of the recovery test: write the FPGA sector back, never the picture
ksh flash.sh PACKS arm yes          recovery test: clear the 4-byte FPGA tag only (the "apply" after it writes the picture too)
```

`PACKS` is an absolute path, for example `/fs/usb0/packs`. Working files and `report.txt` are in `/mnt/hbuser/bootscreen` (hard disk,
about 40 MB). The report is also copied to `PACKS/report.txt` at the end. Do not send the script's output to a file on the stick: the
stick may be pulled after the first erase, nothing else is read from it then.

| Exit code | Meaning |
|---|---|
| 0 | done |
| 1 | refused, nothing written, the unit starts normally |
| 2 | failed, but an old or the original picture is complete and the unit starts normally |
| 3 | **left in recovery mode**: run `apply` again now. Do not leave the unit like this |
| 4 | **broken picture and recovery mode is off**: do not switch off, do not restart, run `apply stock yes` now |
| 5 | refused, nothing written, **not known** how the unit starts: refused before the flash was read, no good originals, the flash is not this unit's, or the picture in it is unknown |

`check` and every refusal also give 3 or 4 when they find the unit in that state. `arm` always ends with 3 when it worked.

## What it does

1. Finds a good set of the unit's own content (`fs0p0`, start of `fs0p2`, `fs0p4`, FPGA sector, original picture): first the one saved on the
   hard disk by an earlier run, then a fresh copy from the stick. Good = both copies of the picture and of the FPGA sector are equal, the
   sizes are right, and it matches the flash. The second copy of the FPGA sector is taken from another pack than stock, so one more pack
   must be on the stick at the first run. Copies the pack to write to the hard disk and compares its two copies.
2. Compares the flash with the unit's own backup: `/dev/fs0` from 0 to 0x73ffff in one go, and the whole recovery system (`/dev/fs0p4`).
   The picture must be stock, one of the packs on the stick, or one that this script wrote (copies on the hard disk). Otherwise it refuses.
3. Saves the good set on the hard disk, if it came from the stick, and copies of the picture in the flash (`last.bin`) and of the
   one to write (`next.*` and `next2.*`, two pairs).
4. Before every erase of the FPGA sector, sets the 4 bytes of the tag `.HDG` at 0x40000 to 0, so that an erase which is cut off
   cannot leave the tag in front of a damaged FPGA image. The file `tagtest` marks the zeros as its own: after a cut there the stick
   writes only the sector back, or the picture if a picture write was under way (file `writing`). Erases the FPGA sector 0x40000-0x7ffff and compares that it is empty. A start now leads to the recovery system. For a picture write always the
   whole sector, never only its header: BMW's recovery system can repair a header by itself (research-flash.md, section 4), and the next
   start would then run a half written picture.
   `arm` (the recovery test) is the exception: the picture is complete, so it only sets the 4 bytes of the tag `.HDG` at 0x40000 to 0,
   without erasing. If BMW's system puts them back, the next start is the normal one without any help. If not, the stick writes the sector
   back (it knows the mark is its own by the file `tagtest` in the working folder). Stops here, exit code 3.
5. Makes the file `writing` (removed at every good end, and when a later run finds a complete picture and a good FPGA sector).
   Erases and writes 0x680000-0x73ffff, compares. Three tries, then the original picture, three tries.
6. Only if step 5 compared equal: erases the FPGA sector, writes it with the tag left empty (`fpga-notag.bin`), compares, and only then
   writes the tag. Compares everything again from 0 to 0x73ffff.
   If the picture is not equal in this last comparison, the FPGA sector is erased again (exit code 3). If that fails three times, the
   original picture is written without recovery mode, three tries: exit code 2 or 0, or 4 if this fails too. That is only done by `apply`
   and only if the picture is surely half written, see below. `arm` never writes the picture.

The saved set is only replaced when it no longer passes the checks of step 1, and only by one that does. A damaged stick, a full disk or a
missing stick cannot harm it. After the first `apply`, `apply stock yes` works without the stick (give any path as PACKS), also with
a pack in the flash that this script wrote. After a firmware update the saved set no longer matches the flash; packs from a new backup then
replace it.

**Broken picture (exit code 4).** The picture in the flash counts as half written only if everything outside the picture sectors matches,
including the FPGA sector, *and* `writing` exists, *and* a pair of equal copies of the picture written last is there, *and* the flash is neither that
picture nor the original. Then `apply` continues. In every other case an unknown picture is refused (exit code 5) and never overwritten.

**Other recovery system in the flash than in the backup.** Normal state: refused. Recovery mode: `apply` goes on with a warning. Broken picture:
recovery mode is not used, the original is written directly. FPGA sector partly written: the picture is not written. If it is a complete known
one, only the FPGA sector is written back (exit code 2, or 0 if it was the wanted one); otherwise put all packs on the stick.

Apart from `writing`, the state is always read from the flash. After a power loss, run the same command again (or `apply stock yes`).
If the unit was restarted in between, that is in the recovery system: same script, same stick, same paths.
A partly erased or partly written FPGA sector is recognised (everything else up to the picture must match) and erased again
first.

HUP, INT, TERM and PIPE are ignored, so a lost telnet session does not stop it. A lock in RAM stops a second copy; it is gone after a
restart. If the script was killed, delete the lock file named in the message instead of restarting.

## Evidence for the tools

From this car's firmware (FS0.IMG), by disassembly unless marked. "Emulator" = run for real: the car's `ksh`, `cat`, `cp`, `cmp`, `flashit`
and the car's `devf-generic` with the car's options, on an emulated CFI NOR chip holding a copy of the 128 MiB backup.

| Fact | Source |
|---|---|
| Normal system: `ksh cp mkdir` (boot image), `cat flashit sync rm` (root image), `cmp` in `/mnt/EFS_RO/opt/bin`. Recovery system: all but `sync`, `cmp` in `/opt/bin` | file lists |
| Not on the unit: `dd`, `head`, `stat`, any hash tool; `ls` is missing in the normal system's images | file lists |
| `/mnt/hbuser` is mounted read-write at the same place in the recovery system (`boot_BL.sh`, `mnt_hd.sh`, `/etc/fstab`) | scripts |
| The recovery system starts the same `proc_scriptlauncher` for USB sticks | `boot_BL.sh` |
| `flashit` works on `/dev/fs0` with absolute offsets; a script of the unit itself uses `flashit -a 0x00040000 -e 0x000C0000` | binary, EFS_RO |
| `flashit -a A -e LEN`: erases whole sectors from A rounded down to A+LEN rounded up, then reads back that it is empty | binary |
| `flashit -a A -f FILE`: programs without erasing. With `-d` it erases the sectors first. Then it reads back and compares. Length = file size | binary |
| `flashit -x` **skips** this comparison (research-flash.md guessed the opposite) | binary |
| `flashit` ends with 1 on every error, 0 otherwise. The script does not rely on it | binary |
| `cmp`: `- FILE differ: char N, line L` with N from 1 and exit 1; different length `cmp: EOF on NAME`, exit 1 (2 if `-l` had printed differences) | binary, emulator |
| `mv` is not used: if it cannot rename, it starts `/bin/rm`, but on this unit `rm` is in `/usr/bin` | emulator |
| `cmp` treats a read error like the end of the file. So "EOF on" is never taken as "equal": a byte that must differ stands behind the data and its position is checked | binary |
| `/dev/fs0` can be erased and written while its file systems are mounted, also with the driver options of the normal system (`-R`) | emulator |
| Before each erase the driver asks the chip if the sector is write protected (command 0xC0); if so, `flashit` fails with "Read-only file system" and nothing is changed | emulator, seen on the bus |
| Sector size 256 KiB, partitions fs0p0 to fs0p7 as in research-flash.md | emulator, driver output |
| The IPL takes the recovery FPGA image if the first sector is empty **or** if loading it into the FPGA fails (then the next `.HDG` image is used, and with it the EMERGENCY system) | IPL 0x80003d64-0x80003d9a, 0x80002c40 |

The emulated chip is QEMU's `pflash_cfi02` with a private change: 128 MiB, 256 KiB sectors, buffered programming, and "not protected" as
the answer to 0xC0. On it `check`, `apply`, `apply stock`, `arm`, and a kill in the middle of writing followed by a new start with the
driver options of the recovery system were run. The hard disk was replaced by RAM, the USB stick by files in the boot image.

## Not proven

- `cmp` is copied to RAM before the first write, because the flash driver may unmount the flash file systems (`/mnt/EFS_RO`) when
  `/dev/fs0` is written (reported by isaacrivas10 from the driver code; not checked here).
- When BMW's recovery system repairs the tag: two callers of the routine were found in its code, not what triggers them.
- On hardware, erase and picture write ran once, on one F25, without an interruption. Restoring the original has not run there. Do the
  recovery test (`arm`, 4 bytes programmed) first on every unit.
- That no sector is write protected in the real chip. BMW's own programming application only uses the erase command, never the unlock
  command, and a script of the unit erases the FPGA sector with plain `flashit`. A protected FPGA sector would end with exit code 2
  before anything has changed, and so would a protected first picture sector (0x680000), after the FPGA sector is written back. **A
  protected second or third picture sector (0x6c0000, 0x700000) ends with 3 and stays there:** `flashit -d` erases all sectors before
  it writes, so neither the flasher nor the recovery stick can put the first sector back (`car/test_recovery.py`, fake flash).
- That an FPGA sector without its tag always makes the unit start the recovery system: it follows from the load check in the IPL, not
  tested on a unit. The flasher clears the tag before every erase and writes it last, so a half erased or half written sector never has one.
- A FPGA sector that can no longer be erased but can still be programmed stays without its tag: the unit is then left in recovery mode for
  good. That needs a flash fault in the middle of a run.
- That E-Sys can repair a unit that was left in recovery mode. It must also program the FPGA unit, see research-flash.md, section 4.
- If the last comparison finds a broken picture, the FPGA sector then cannot be erased three times, and the original picture cannot be written
  three times either, nothing protects the next start (exit code 4). A power loss during that repair is not protected either.
- Whether the unit goes to sleep or is reset by the IOC during a long run. Charger on, ignition on.

## Tests

`car/test_flash.py`, Linux with `mksh`: `cd car && python3 -m unittest -v test_flash` (20 minutes with one process
per test at the same time). Fake 128 MiB flash, fake `flashit`
with NOR behaviour (writing only clears bits, erase per sector). Power off at every tool call and in the middle of every erase and write,
errors once and permanent, wrong unit, damaged packs, damaged saved files, complete picture without its pack, full disk, stick pulled. After each: never a normal start with a
broken picture. The one
exception is a picture that is bad in the last comparison when no erase works any more = exit code 4.

`car/test_recovery.py` (same requirements, about 10 minutes) cuts the power inside every erase and write (at single bytes, half erased),
then runs the stick's own recovery script instead of `flash.sh`; it also covers write protected sectors and worn cells.

`pc/verify_stick.py STICK [FS0.IMG]` checks a finished stick on the PC: hashes, boot image checksums with every picture, only the
splash differs, and that the packs belong to the dump. Run it before the stick goes into the car.
