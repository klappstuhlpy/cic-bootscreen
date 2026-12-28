# CIC boot screen plugin: plan (also the spec)

Goal: the user picks a boot picture (any iDrive generation or own image) and the CIC HIGH shows it natively at boot,
by replacing etc/splash_wide.png / splash_narrow.png inside the compressed boot IFS. Standalone app on
josemalm32/cic-plugin-framework (CFW) with a USB stick installer. Still pictures only; animation is a later version.

## Global Constraints
- Read docs/research-flash.md before anything that touches the image or flash. It is binding.
- No BMW data in git: no firmware, flash dumps, extracted pictures or video, or packs built from them. Tools build them
  on the user's PC from the user's own files. Screenshots in docs/images are allowed.
- Never write to a real device. Flash code is tested only against ordinary files / fake devices and the emulator.
  Nothing is deployed to a car.
- Replaced PNGs have exactly the original byte size; the compressed stream is no longer than the original;
  only absolute flash 0x680000-0x73ffff may differ from the original; image checksums/trailers are correct.
- The flasher refuses unless the unit's current flash content matches a known hash, saves the original sectors before
  erasing, verifies every write, and keeps the unit bootable in the recovery system until the splash sectors verify
  (order in docs/research-flash.md verdict). It refuses without an explicit user confirmation.
- Never claim in-car compatibility: everything is untested on hardware and the docs say so.
- Git: author is the configured git user only. No Co-Authored-By, no AI attribution, no session links.
- CFW is PolyForm Noncommercial 1.0.0: keep its required notice; this project is noncommercial.
- Smallest thing that works; no unrequested features.

## Inputs on this PC
- Car flash backup: C:\Users\bened\Desktop\KFZ Codierung\CarPlay\car\Backup_CIC_2026-12-22\FS0.IMG
- Emulator repo (IFS parser/decompressor emulator/image/ifsinfo.py, mkifs.py): ..\bmw-cic-emulator ; WSL copy /home/parzival/emu-build
- CFW checkout: C:\ti\work\cfw ; QNX 6.3.2 SDK Docker image bmw-cic-sh4-sdk:qnx632
- NBT pictures: C:\Users\bened\psdz-nbt\extracted\swfl_0000271a.bin.007_051_002\hu-omap\fs\sda0\repository\istep\opt\car\data\eva\images
- Python: py -3.13 (Windows) or python3 (WSL Ubuntu)

## Task 1: PC pack builder
`pc/` Python tool (runs on Windows and Linux): from the user's FS0.IMG and a picture (PNG, any size) build a "pack":
the patched 768 KiB (0x680000-0x73ffff), plus a small manifest (name, sha256 of the expected original range, sha256 of
the patched range, sha256 of the FPGA sector 0x40000-0x7ffff of that unit, format version). Picture is scaled/letterboxed
to 1280x480 and 800x480 and reduced until it fits the original PNG byte size, then padded to exactly that size, in a PNG
format the CIC's libimg accepts (match the original's colour type unless proven otherwise).
Also a batch mode that turns the NBT eva_splash_*.png folder into one pack per picture with readable names, and a
"stock" pack that restores the original.
Test: round trip on the real backup when present (skip otherwise): rebuilt boot image decompresses, only the two PNG
files differ, checksums valid, only the allowed range differs. Plus tests with a synthetic image that run without BMW data.

## Task 2: flasher for the unit
`car/` script(s) for QNX 6.3 ksh (only tools the unit really has; check research and the firmware) that apply a pack or
restore: check, save originals to USB/HDD, FPGA-sector order, erase/write/verify, clear report file, resumable after
a failure. All device paths overridable so tests run against a fake 128 MB flash file on the host.
Tests: happy path, wrong unit, wrong pack, no space, write failure injected at every step (flash always ends either
original or recovery-armed, never "normal boot with a broken splash"), restore.

## Task 3: CFW app, stick installer, emulator run
CFW app (SDK from C:\ti\work\cfw) with a menu that lists packs, shows which is active, applies one after an explicit
confirmation, and restores stock. A build script produces the USB stick tree (CFW + app + the user's packs).
Run it in the emulator against a fake flash (the emulator has no /dev/fs0*; never add one that could reach a real unit).
Also prove in the emulator that the CIC's own layermanager displays a patched splash PNG (splashScreen= in its cfg).
Save screenshots to docs/images.

## Task 4: documentation
README with screenshots: what it does, risk and what is untested, requirements, building packs, installing, using,
restoring, the recovery test to do on the car first, how it works. NOTICE/LICENSE. Plain English.
