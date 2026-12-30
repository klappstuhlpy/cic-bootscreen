# How it works

An overview. Addresses are offsets in `/dev/fs0`, the 128 MiB flash chip. The details and the evidence are in the linked files. **Seen on one
car only** (one F25): what ran there and what did not is in [safety.md](safety.md).

## The chain

```
 PC                                         USB stick              unit
 --                                         ---------              ----
 dump of your flash --+
                      +-> pc/bootpack.py --> packs/ ----+
 your pictures -------+                                 |
                                                        |
 car/menu/*.c --> car/menu/build.sh --> menu, restart --+
 car/flash.sh, car/stick/run.sh ------------------------+
 car/stick/stick.sh --> encoded as copie_scr.sh --------+
                          (pc/build_stick.py)           |
                                                        v
                        BMW's proc_scriptlauncher starts copie_scr.sh
                                                        |
                   normal system: menu --> run.sh --> flash.sh --> flash
                   recovery system: no menu ------->  flash.sh --> flash
```

## Flash layout

| Range | Content | Changed? |
|---|---|---|
| `0x0000000` | IPL, BMW's boot loader | never |
| `0x0040000`-`0x007ffff` | **FPGA sector**: first sector of the FPGA image, starts with `.HDG` | erased, and written back unchanged |
| `0x0100000` | recovery copy of the FPGA image | never |
| `0x0280000`-`0x0723903` | normal boot image: header, startup program, compressed file system with the splash | only the next line |
| `0x0680000`-`0x073ffff` | **picture sectors**: the last three erase sectors of that image, 768 KiB | yes |
| `0x0740000` | root file system | never |
| `0x6dc0000` | recovery ("emergency") boot image | never |

An erase sector has 256 KiB. The boot picture is `etc/splash_wide.png` (1280x480) or `etc/splash_narrow.png` (800x480) inside the
compressed file system. `layermanager`, a BMW program, draws it at the start.

## Boot chain

```
 power on
    |
   IPL -- valid FPGA image at 0x40000? -- yes --> normal boot image, if its first 0xd108 bytes have the right checksum
    |                                                 |
    |                                                 +--> unpacks the file system. NO checksum on it, and no signature
    |
    +---- no --> FPGA copy at 0x100000 --> recovery boot image at 0x6dc0000
```

Read in the code of the IPL and the startup program, not watched on a unit. Two things follow:

- A changed picture is accepted, because nobody checks the compressed part.
- For the same reason a **half written** picture is not noticed either. The IPL starts the broken image, and the unit probably hangs. That is
  the brick case, and the reason for the write order below.

Details: [research-flash.md](research-flash.md), sections 1 to 3.

## How a pack is built

`pc/bootpack.py`, only on the PC, and only from a dump of the same unit:

1. **Check the dump**: exact size, the checksums of both boot images, FPGA image equal to its copy, splash files are the original ones.
2. **Unpack** the file system: 172 chunks, each a 2-byte length and one LZO1X stream, up to a zero length.
3. **Make the two PNGs**: scaled, centred on black, 8-bit RGB. If one is larger than the original file, colours are rounded, then detail is dropped.
   Then it is filled with zeros to **exactly the old file size**, so no directory entry changes.
4. **Compress** only the chunks that changed. The whole stream must **not be longer than the old one**; if it is, the PNGs are made
   smaller. The rest is filled with zeros.
5. **Correct two checksums** (sum of all 32-bit words is 0): the one of the unpacked file system and the one of the stored image. The third, of
   the startup part, covers nothing that changes. It is the only one the IPL checks at the start.
6. **Check the result**: unpack it again, compare it with what was wanted, and check that nothing outside `0x680000`-`0x73ffff` is different.

A pack holds these 768 KiB twice, the original, and the FPGA sector. The two copies replace a hash on the unit, which has no tool for one.
Details: [pack-format.md](pack-format.md).

## How the flash is written, and why in this order

`car/flash.sh`. It uses the unit's own `flashit` and `cmp`.

| Step | What | Power loss now leads to |
|---|---|---|
| 1 | Compare the flash with the backup, including the recovery system. Refuse if anything is different | normal start |
| 2 | Save the originals on the hard disk and compare the copies | normal start |
| 3 | **Erase the FPGA sector**, check that it is empty | see below |
| 4 | Erase and write the picture sectors, compare. Three tries, then the original picture | recovery system |
| 5 | **Only if equal:** write the FPGA sector back, compare everything again | see below |
| 6 | Done | normal start with the new picture |

The erased FPGA sector is the safety catch: while it is empty, the IPL should start the recovery system and not the broken picture. BMW's own
programming uses the same idea. *Inferred* from its code: it only sets the first 4 bytes to zero. We erase the whole sector, because the same code can put
these 4 bytes back by itself.

*Inferred, not proven:* that a **partly** erased or written FPGA sector (power loss during step 3 or 5) also leads to the recovery system. If
the IPL accepted a damaged FPGA image instead, a power loss at that moment could brick the unit, although the picture is complete then.

There are rare repair cases in which the picture is written without this catch. They are listed in [safety.md](safety.md#risk).
Every step is described in [flasher.md](flasher.md#what-it-does).

## Recovery

If the unit was interrupted, it should come up in the recovery system. That is a small complete system with the same script launcher for USB
sticks. The same stick then runs `stick.sh`, part `recovery()`: only if `flash.sh check` says that the unit is in recovery mode, it writes the
**original** picture, writes the FPGA sector back, and restarts. It leaves the flash alone if it looks like a programming by E-Sys has begun. The
recovery system has been started on one unit only (F25, the recovery test). The menu has a recovery test for that reason.

## Stick and menu

- `copie_scr.sh` is started by BMW's launcher when the stick is inserted. It copies the programs to RAM and starts the menu.
- The menu (`car/menu/menu.c`, logic in `pages.h`) draws on a layer over the normal screen. It reads the knob from the memory of `HmiMain`, as the
  install menu of the CarPlay stick does, from which this code comes.
- The menu never touches the flash. It starts `run.sh`, which starts `flash.sh` as a process of its own and writes its output and exit code to
  a file in RAM. The menu shows that file. So the menu can crash or be started again without harm to a running write.

Details: [menu.md](menu.md).

## How it is tested

| Where | What |
|---|---|
| PC, `pc/test_bootpack.py` | pack builder with an artificial image, and with a real dump if you have one |
| PC, `car/test_flash.py` | the real `flash.sh` with a fake flash that behaves like NOR. Power off at every tool call and in the middle of every write |
| PC, `car/menu/test_menu.py`, `pc/test_build_stick.py` | the menu's logic, `run.sh`, and every branch of `stick.sh` |
| Emulator, normal system | the menu on the screen of the car's own software, driven with the knob. The flash is a **file**, the emulator has no `/dev/fs0` |
| Emulator, separate small set-up | the car's own `flashit` and flash driver on an emulated flash chip, with `flash.sh` |
| Emulator, `layermanager` | the car's own program draws the picture out of each pack |

The emulator is [bmw-cic-emulator](https://github.com/isaacrivas10/bmw-cic-emulator). It runs the car's own software on emulated hardware. What it cannot show:
the IPL, the recovery system, and a start from the changed flash were not run in it.
