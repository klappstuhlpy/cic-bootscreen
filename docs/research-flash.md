# Changing the CIC boot splash in flash: facts before writing code

Date 2026-12-28. Static analysis only, nothing was run on or written to a unit.
Source: `FS0.IMG`, the flash backup of the author's unit ("this car", 1123S Build 46; not in the repository). All addresses are chip offsets in `/dev/fs0` unless marked "p2+".
IPL addresses are virtual (`0x80000000` + file offset in fs0p0). Startup addresses are `0x88010000` + p2 offset.

Labels: **PROVEN** = bytes, strings or disassembly read. **INFERRED** = follows from evidence, not observed. **UNKNOWN** = not answered.
"PROVEN" here means proven in the code, not tested on hardware.

## 0. Short answers

| Question | Answer | Label |
|---|---|---|
| Does the IPL check a signature, CRC or RSA of fs0p2? | No. It checks the magic, the APPLICATION mark and a 32-bit sum over the first 0xd108 bytes only | PROVEN |
| Is the compressed part (where the splash is) checked at boot? | No, by neither IPL nor startup | PROVEN |
| Does the IPL fall back to 0x6dc0000? | Yes, but only if p2's first 0xd108 bytes are bad, or the main FPGA image at 0x40000 is bad | PROVEN |
| What if only the splash sectors are bad? | **No fallback.** The IPL starts the broken image | PROVEN (selection), INFERRED (hang or reboot loop) |
| Can the fallback system rewrite p2? | It contains BMW's flash application, `flashit`, USB, Ethernet, telnet and the `copie_scr.sh` launcher | PROVEN (contents), INFERRED (works on this car) |
| Does erasing a p2 sector crash the running system? | No code runs from p2; both file systems are in RAM | PROVEN for the copies, INFERRED for "no crash" |

## 1. Layout of the boot image (fs0p2, chip 0x280000)

Startup header, little endian (PROVEN, bytes at 0x280000):

| Field | Value |
|---|---|
| signature / version | 0x00ff7eeb / 1 |
| flags1 | 0x09 = virtual, LZO |
| header_size / machine | 0x100 / 0x2a |
| startup_vaddr | 0x880138e0 |
| image_paddr, ram_paddr | 0x08010000 |
| ram_size | 0xa77f60 |
| startup_size | 0xd108 |
| stored_size | 0x4a3904 |
| imagefs_size | 0xa6ae58 (unpacked) |
| +0x40 info record | type 0x8000, size 8, value **0x100bde31**. Top nibble 1 = APPLICATION |

The image at 0x6dc0000 has the same structure, stored_size 0x4e9c8c, mark **0x300bde31**. Top nibble 3 = EMERGENCY.

Compressed part (PROVEN, all chunks decoded):

- From p2+0xd108: 172 chunks. Each is a big-endian u16 length and one LZO1X stream. Unpacked chunk size is 64 KiB for most; 61440, 4096 and 44632 also occur.
- Last chunk ends at p2+0x4a38fd. Then `00 00 00`, then the 4-byte checksum. The startup loop at 0x880176a0 stops at a **zero length word**, not at a size. The terminator must stay.

Checksums. All are "sum of all little-endian u32 = 0" (PROVEN, all recomputed as 0):

| Checksum | Where | Covers | Read at boot by |
|---|---|---|---|
| startup trailer | p2+0xd104 | p2+0 .. 0xd108 | IPL |
| stored-image trailer | p2+0x4a3900 (`5e 20 2c df`) | p2+0xd108 .. 0x4a3904 | nobody at boot, only the IPL command `scan` |
| imagefs trailer | last 4 bytes of the unpacked imagefs | unpacked imagefs | no reader found in the normal boot path |
| root ImageFS trailer | end of the image at 0x740000 | that image | not affected |

A tool must still fix the stored-image and imagefs trailers.

Free space: the image ends at 0x723904, then 0xff up to 0x740000, where the root ImageFS starts. Slack = 0x1c6fc = **116,476 bytes**.

Splash position (PROVEN):

| File | Size | Chunks at | Erase sectors of p2 |
|---|---|---|---|
| etc/splash_wide.png | 245,617 | p2+0x433b16 .. 0x47f82f | 16, 17 |
| etc/splash_narrow.png | 177,297 | p2+0x470729 .. 0x49e5a4 | 17, 18 |

Useful consequence: if each new PNG is padded to the old file size, no directory entry changes. If the new compressed stream is
not longer than the old one, it can be filled with zeros up to the old trailer. Then **only sectors 16, 17 and 18
(0x680000 .. 0x73ffff, 768 KiB) change** and the header sector is untouched. Later chunks move and must be rewritten too; they are in the same sectors.

## 2. What the IPL checks

PROVEN, from the disassembly of fs0p0:

- `0x80003c20` main: looks for a `.HDG` FPGA image, sector by sector, starting at 0x40000. It loads it into the FPGA (`0x80002c40`).
- `0x80003590` chooses the image. If the FPGA came from the first place, it wants an APPLICATION image. Otherwise it wants an EMERGENCY image.
- `0x8000347c` scans the flash per sector for the magic 0x00ff7eeb and compares the mark.
- `0x800055f8` checks the image. It is called with r7 = 1, which **skips the data checksum**. Only the sum over startup_size is checked.
- `0x800056e0` copies the header and the startup to RAM and jumps to it. The LZO unpacking is done later by the startup program.
- The text "=== DATA CHECKSUM ERROR! ===" belongs to the `scan` listing (`0x80003678`), not to the boot path.
- No RSA or hash strings, and no signature step in this path.

Startup (PROVEN): the unpack function `0x880175e0` / `0x880176a0` has no checksum step. An LZO error prints "fail" and it **continues**.
The "Checksum failed on image" texts belong to the restore-from-RAM (RIFS) path. That path needs an option that this image does not pass
(`startup-sh7785 -v -n84M -Nl6target`) (INFERRED).

Stored hashes elsewhere:

- The three checksum constants of p2 do not occur in fs0p1, p3, p5 or p6 (PROVEN).
- `/mnt/logistics/*.bst` (p6) holds BMW records per software unit. `CicHighEceUsaRoot` has signature code (`CHBSignatureIf`, `CDiagnosticTriggerCheckMemory`), whose strings tie it to data received from a tester (PROVEN strings). No check of p2 at boot was found (INFERRED: there is none). It was not traced instruction by instruction.
- `srv-starter-QNX`: does not name `/dev/fs0` (PROVEN).
- `CicHighEceUsaRoot` opens `/dev/fs0` in one place (`0x82f7ee4`): it unmounts the flash file systems and stops the driver. No p2 read (PROVEN).
- The EEPROM and `hbdata` contents are not in the backup: UNKNOWN. A later BMW diagnosis or programming session could report p2 as changed: UNKNOWN.

## 3. If p2 is corrupt or half written

I rebuilt the IPL selection in a small model and ran it on this car's image. It models the selection only.

| Flash state | IPL starts |
|---|---|
| as it is now | APPLICATION 0x280000 |
| p2 sector 0 erased | EMERGENCY 0x6dc0000 |
| one bit wrong in the startup part | EMERGENCY 0x6dc0000 |
| FPGA sector 0x40000 erased | EMERGENCY 0x6dc0000 |
| **p2 sectors 16-18 erased, sector 0 intact** | **APPLICATION 0x280000, with broken data** |

The last row is the brick case. No boot counter or automatic switch to the emergency image was found in the IPL.
Then only the serial console is left: a held-low RX line on SCIF1 brings the IPL command line, with `boot <addr>` and `zmodem` (PROVEN in code).
Access to that line on this unit is not verified.

The fallback on this car is complete (PROVEN):

- Emergency image: all three checksums are correct.
- Emergency FPGA image at 0x100000: byte-identical to the main one at 0x40000.

What the emergency system contains (PROVEN, unpacked):

- `usr/HBproject/Bootloader`: BMW's programming application. It has UDS and KWP sessions, erase, write and verify through `/dev/fs0`, and it starts `dev-mlb` (MOST).
- `flashit`, `flashctl`, `devf-generic`, `ksh`, `cp`, `cmp`.
- `io-usb`, `devb-umass`, `fs-dos`, `vdev-medialaunch`, and `proc_scriptlauncher`, the same build label as in the normal system. It looks for `copie_scr.sh`.
- USB starts if PCI 1131:1562 exists. This car has it (slog.txt).
- Network with static 160.48.199.99 on en1 if coded so, USB-Ethernet with the same address, and `telnetd`.

So recovery by E-Sys, by USB stick, or by telnet is plausible. **None of the three has been tested on this car** (INFERRED).
BMW's own programming uses this same system. But E-Sys must then also program the FPGA unit, see section 4.

## 4. Writing flash on a running unit

Driver (PROVEN, `starter.cfg` process 11):
`/sbin/devf-generic -t10 -r -b9 -s0x0,128m,,,,,,1000,20 -p400,16 -R`. One driver process owns the whole chip, so all access goes through it.

Erase sector: **256 KiB (0x40000)**. PROVEN: F3S unit header at 0x1c0000 has unit_pow2 = 0x12, and the IPL finds the first FPGA image exactly one sector in.

Tools in the normal system: `/bin/flashit` and `/usr/bin/flashctl`. `flashit` options from the disassembly:

| Option | Meaning | Label |
|---|---|---|
| `-a` hex | chip address | PROVEN |
| `-e` hex | length to erase | PROVEN |
| `-f` file | file to program. **Without `-d` it does not erase first** | PROVEN |
| `-d` | erase before programming | PROVEN |
| `-p` | device, default `/dev/fs0` | PROVEN / default INFERRED |
| `-x` | skip the read-back and compare that `flashit` otherwise always does (corrected later, see flasher.md) | PROVEN |

A raw `write()` or `cp` to `/dev/fs0p2` without an erase only clears bits and would damage the image.

Execution from flash:

- Boot IFS: unpacked to RAM at 0x0801d108 .. 0x08a87f5f (PROVEN, syspage in `sh7785-callouts.md`).
- Root ImageFS (0x740000): `memifs2 -q -L -C 8 -3 -o 0x00740000 /`. It allocates RAM (`mmap` without a file, `0x8042f78`), copies the image and mounts the copy from `/dev/mem` (PROVEN). The 84 MB "nvram" block is probably its place (INFERRED).
- EFS_RO and HBpersistence are read through the driver, which serializes access. A sector erase can delay them (INFERRED).
- So erasing sectors in p2 should not crash the running system (INFERRED). Sector 0x700000 ends exactly where the root ImageFS begins, so an address error of one sector would hit it.

How BMW does it (code of `Bootloader` in the emergency image, corrected 2026-12-29; an earlier version said that it erases the sector):

1. Before the first erase ("modifying FPGA", `0x80f107c`-`0x80f10ba`) it queues a command for address **0x40000 with 4 bytes of data, all zero**
   (PROVEN). That it is a plain write without an erase is INFERRED: the command has another type (0) than the erase after it (1), and the way back
   in step 4 needs the rest of the sector. So only `.HDG` is gone.
2. From then on every reset leads to the emergency system: the IPL finds no `.HDG` there (INFERRED).
3. It then erases, writes and verifies the parts.
4. The way back, `0x8107590` ("Try to restore FPGA", PROVEN): read the sector, put `.HDG` over the first 4 bytes **of what was read**, erase, write. If
   byte 4 is 0xff it gives up: "FPGA Erase, no restore Possible". If the first byte is already `.`, it does nothing. One of its
   two callers waits first (argument 5000). The restore request (`0x810785c`)
   starts a 5 s timer and tries at once; the timer (`0x8107810`) is the second try, if the first found the sector erased. Its only sender is
   `responseCheckProgDeps` (`0x80e3c34`), and only if BMW's check of the programming dependencies is OK: once at the start of the recovery
   system for wake-up reasons 5, 10 or 42 (`0x816416c`), at the end of a programming, and on a hard reset in a KWP session. So a real unit
   may put the tag back by itself; which wake-up reason it reports there is unknown. The check appears to look only at the list of installed
   software units, not at the picture (found by isaacrivas10, issue 1; not checked again here).

A script in fs0p3 does erase: `erase_FPGA`: `flashit -a 0x00040000 -e 0x000C0000`.

What follows for this project (INFERRED, not tested):

- **After our full erase BMW's code cannot restore the FPGA sector.** An E-Sys run that does not program the FPGA software unit may finish and
  leave the unit in the emergency system. So E-Sys has to program that unit too, not only the ones that differ.
- **We erase the whole sector and never only invalidate the header.** With the rest intact BMW's code could put `.HDG` back by itself. The next
  start would then be the normal one, with a half written picture: the brick case.
- "First 4 bytes zero, rest intact" is BMW's programming, not an unfinished run of ours. `car/stick/stick.sh` leaves the flash alone then.

BMW therefore does not write p2 from the normal system. The PSdZ archive was not needed and not opened, so the tester's exact order is UNKNOWN.

## 5. Verdict

It can be done from a script on the running unit, with a remaining risk. It is **not** safe to just write the splash sectors:
a power loss in that moment leaves the state without fallback. The emergency path must be armed first, as BMW does, but with a full erase (section 4).

Order:

1. **On the PC:** build the new sectors 16-18 from this car's own dump. Same PNG file sizes, compressed stream not longer than before, both trailers fixed. Unpack the result again and compare every other file byte for byte. Boot it in the emulator.
2. **On the unit, read only:** compare p2, 0x40000, 0x100000 and 0x6dc0000 with the dump the build was made from. Stop at any difference. Check the emergency image checksums again.
3. Copy the new sectors, the original sectors and the FPGA sector to the hard disk and the stick. Verify the copies.
4. **Arm:** erase 0x40000 .. 0x7ffff. Read back that it is empty. From here a reset leads to the emergency system.
5. Erase and program 0x680000 .. 0x73ffff. Read back and compare. On an error, retry, then write the original sectors back.
6. **Disarm, only after step 5 compared equal:** program 0x40000 .. 0x7ffff with the original FPGA sector. Read back and compare.
7. Restart.

If power fails between 4 and 6, the unit starts the emergency system and needs the original sectors and the FPGA sector written there.

If the new stream is longer than the old one, the header sector changes as well. Avoid that; reject such an image.

Before the first write on the car:

- **Test the recovery first.** Prove that a stick works in the emergency system. The honest test needs step 4 and step 6 alone, without touching p2. Its risk is an emergency system that does not start: then only the serial console or a chip programmer is left. If it starts, telnet or E-Sys with the FPGA unit may be a way back (untested).
- A charger on the car, and the unit kept awake. If the IOC cuts power or resets during the write: covered by the armed state.
- `CLAUDE.md` rule H1 of the emulator repo forbids any `/dev/fs0*` write. The user must lift it explicitly for this.

## 6. Open points

- The emergency system was started on this car once (recovery test, 2026-12-30): it ran the USB script and BMW's code put the FPGA tag back.
  Telnet and E-Sys there are untested.
- Every start of it runs `boot_BL.sh`: that deletes `/mnt/logistics/20101800.bst`, renames seven others (for example `20300000.bst` to
  `21300000.bst`) and deletes `/mnt/hbdata/IBA/swe1/*.zip` (PROVEN, script).
- What a unit does with broken compressed data (hang or reboot loop).
- Whether a reset by the IOC can happen while the driver is erasing.
- (Answered in flasher.md: `flashit` compares by itself and ends with 1 on an error.) The tool still compares by itself with `cmp`.
- Whether BMW diagnosis notices the changed p2.
