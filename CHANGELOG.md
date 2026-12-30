# Changelog

## v0.1.0 (2026-12-30)

First release: change the boot picture of a BMW CIC HIGH from a USB stick, with a menu on the screen.

**This writes to the flash the unit starts from and can brick it.** Read [Risk, recovery test and rules](docs/safety.md) first.

- Menu on the unit: choose a picture, restore the original, recovery test, restart.
- The flasher compares the flash with your own backup before it writes, compares afterwards, and can go on after an interruption.
- PC tools that build the stick from a flash dump of your own unit. There is no ready-made stick. The original NBT boot pictures are included; no flash dumps are shared.
- Pictures whose name ends in another size than the screen (`-WIDTHxHEIGHT`) are grey in the menu and cannot be chosen.
- The original NBT boot pictures are in `bootscreens/nbt`, ready to build from.
- A warning before a picture is written while no recovery test has passed on the unit.
- Reading the flash after a write tries the picture written last first, so it no longer depends on where its name is in the alphabet.

**Tested on one car only** (BMW X3 F25, 1123S Build 46): the recovery test passed, a picture was written, the unit restarted and started
with it, and the stick then reported it (reading took about 7 minutes).

**Not yet run on a car:** restoring the original picture, and the stick writing the flash from the recovery system. Both passed in the
emulator or PC tests. The last three points of the list above are newer than the run on the car and have not run on one. Their full test run was not finished.
