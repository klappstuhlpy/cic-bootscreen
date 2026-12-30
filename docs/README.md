# Documentation

**This project has run on one car only** (one F25: recovery test and one picture write; restore and recovery repair not yet, see
[safety.md](safety.md)). Labels used in these files: *proven* (and how: read in the code, PC test, emulator, or that car),
*inferred* (follows from evidence, never observed), *unknown*.

| File | What it is for |
|---|---|
| [how-it-works.md](how-it-works.md) | the whole chain on one page: flash, boot, pack, flasher, stick, menu, emulator |
| [review.md](review.md) | for reviewers: evidence, gaps, open questions |
| [safety.md](safety.md) | for users: risk, what to prepare, the recovery test, rules |
| [menu.md](menu.md) | the stick and its menu: build, use, every message, what was tested |
| [flasher.md](flasher.md) | `car/flash.sh`: commands, exit codes, each step, evidence for the tools it uses, tests |
| [pack-format.md](pack-format.md) | the files `pc/bootpack.py` writes, and what it guarantees |
| [research-flash.md](research-flash.md) | the facts about the flash and the boot loader, with addresses. Everything else is built on it |

## Reading order for a reviewer

1. [how-it-works.md](how-it-works.md), 10 minutes.
2. [review.md](review.md): what we are not sure about, and what we would like you to look at.
3. [research-flash.md](research-flash.md), sections 2 to 4: does the boot loader really behave like this?
4. [car/flash.sh](../car/flash.sh) next to [flasher.md](flasher.md). This is the only file that writes to the flash.
5. [car/stick/stick.sh](../car/stick/stick.sh), the part `recovery()`. It is the only part that writes without asking again.

If you want to use it instead: the [README](../README.md), then [safety.md](safety.md).
