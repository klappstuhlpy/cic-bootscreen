# cic-bootscreen

Replaces the boot picture of a BMW CIC HIGH head unit. Work in progress. **Untested on hardware.**

## Build packs on the PC

You need Python 3 (tested with 3.12 and 3.13) and the flash backup (`FS0.IMG`) of your own unit,
made before its boot picture was ever changed.

```
python -m pip install -r pc/requirements.txt     # Pillow (pictures), python-lzo (LZO1X-999, GPL-2.0)
python pc/bootpack.py FS0.IMG packs my-picture.png path/to/nbt/images
```

This writes `packs/stock` (the original) and one pack per picture. A folder means all its NBT `eva_splash_*.png` files.
Backups and packs contain BMW data: keep them out of git and do not share them. Format: [docs/pack-format.md](docs/pack-format.md).

Tests: `python -m unittest discover -s pc`. Set `CIC_FS0` (and `CIC_NBT`) to include your real backup and pictures.

## App and stick

A CFW app on the unit lists the packs, writes one after a confirmation and restores the original. How to build the stick, how to use it and
what is proven: [docs/app.md](docs/app.md). The script that writes the flash: [docs/flasher.md](docs/flasher.md).
