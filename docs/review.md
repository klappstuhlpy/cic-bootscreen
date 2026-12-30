# For reviewers

Thank you for looking at this. **This has run on one car only**, and a mistake can brick a unit. The aim of a review is to find the mistake before
it does. Start with [how-it-works.md](how-it-works.md).

## What is proven, and by what

| Statement | Evidence |
|---|---|
| The IPL checks only the first 0xd108 bytes of the boot image, and has no signature step in this path | disassembly, [research-flash.md](research-flash.md#2-what-the-ipl-checks) |
| The IPL chooses the recovery image if the FPGA sector is empty | disassembly, and a small model of that code with the real dump |
| The recovery image in this dump is complete, and contains `flashit`, USB, `cmp` and the script launcher | unpacked, checksums recomputed |
| A pack changes only `0x680000`-`0x73ffff` and only the two pictures, and all checksums are right | the builder checks every pack; round trip with a real dump, `pc/test_bootpack.py` |
| The car's `layermanager` draws the 1280x480 picture of all 25 test packs, every pixel equal | emulator |
| `flash.sh` never leaves "normal start with a broken picture" after a power loss at any tool call or in the middle of any erase or write | `car/test_flash.py`, **fake** flash. The repair cases named in [safety.md](safety.md#risk) are the exception |
| `flash.sh` works with the car's `ksh`, `cmp`, `flashit` and flash driver | emulator with an emulated flash chip, run separately from the menu |
| The menu shows every exit code differently, and shows no unknown result as success | `car/menu/test_menu.py` |
| The menu can be shown and used over the normal screen, with a fake flash | emulator, [menu.md](menu.md#proven-and-not-proven) |
| A written flash starts from BMW's boot loader and holds the new picture, which `layermanager` draws exactly | our own patched emulator, 2026-12-30. The upstream bmw-cic-emulator cannot do this test (read in its source only) |
| A picture write from the menu, the restart and the start with the new picture | one F25, 2026-12-30, [safety.md](safety.md) |

## What is only inferred

- The unit hangs or restarts again and again with half written picture sectors.
- A partly erased or partly written FPGA sector also leads to the recovery system.
- Erasing these sectors does not disturb the running system, because everything runs from RAM copies.
- BMW's own programming only sets the first 4 bytes of the FPGA sector to zero, and cannot restore it after our full erase.
- The script launcher has no time limit for a script. Read in its code; nothing else was found that ends a long script.
- BMW's checks do not notice the changed boot image later. No such check was found, but not every program was traced.

## What was never tried

- Restoring the original picture on a car.
- The stick writing the flash in the recovery system of a real unit (it did start there, and found the stick; in isaacrivas10's emulator
  it did write it, issue #1). Telnet and E-Sys there.
- Sleep, heat, a worn or write protected flash, and any unit but one.
- The 800x480 picture on the screen, the menu on an 800x480 unit, and any software version other than 1123S Build 46.
- `flash.sh` with the real `flashit` **and** the menu together.

## Known gaps, left as they are

- **A killed `flash.sh` leaves its lock.** Every further run is refused until the lock file is deleted over telnet or the unit restarts. On purpose: nobody
  can know that no part of it still writes.
- **The menu cannot keep the unit awake.** No safe way was found. The user has to connect a charger.
- **E-Sys is recognised only at its first moment** (first 4 bytes zero, rest intact). Later moments look like an interrupted run of ours. The only
  protection is the rule not to have the stick inserted.
- **Slow with many pictures.** To find the active one, about 7 MB of flash are read per pack.
- `REFUSED` with "not known how the unit starts" (exit code 5) also shows `DO NOT SWITCH OFF OR RESTART` when nothing was written at all. Too
  careful on purpose.
- The first turn of the knob may only wake it, and the knob is ignored for 0.7 seconds after a question appears. There, a press
  within 0.7 seconds after a turn is ignored too.
- The menu finds the knob in the memory of `HmiMain` with instmenu's search. If it finds nothing, the menu only shows the state.
- At most 28 pictures.
- There is no tool here to make the flash dump, and the picture is not animated.

## Open questions

1. **How can a unit that does not start be written again?** The IPL has a serial command line (held-low RX line on SCIF1, `boot <addr>`, `zmodem`),
   read in its code. Has anybody used it? Where is that line on the board? Or is the chip programmer the only way?
2. **Does the IPL really start the recovery system with an erased FPGA sector?** Has anybody seen this on a unit, for example after an
   interrupted programming? What happens with a *partly* erased sector?
3. **Are flash sectors write protected** on a real unit, above all `0x40000` and `0x680000`-`0x73ffff`? The driver asks the chip before an erase, but
   the emulated chip always answers "not protected".
4. **E-Sys and the FPGA unit:** does a normal programming restore the FPGA sector after a full erase, or must the software unit of the FPGA be chosen
   by hand? Does E-Sys reach a unit that is in this state at all?
5. **Recovery system:** where does it mount a USB stick, does it run `copie_scr.sh`, and does telnet answer?
6. **`car/flash.sh`:** please look for a way in which the FPGA sector is written back, or left intact, while the picture sectors are not
   complete. Most important: `at`, `state`, `disarm`, `half_written` and `repair`.
7. **`car/stick/stick.sh`, `recovery()`:** is there a state in which it writes although it should not?
8. Can the emulator start the IPL, or at least the boot image out of a pack? That would close the largest gap that needs no car.

Please open an [issue](../../../issues) with what you find. Do not attach BMW files.

## Run the tests

They need no BMW data. Commands: [pack builder](../README.md#repository-layout), [flasher](flasher.md#tests), [menu and stick](menu.md#tests).
