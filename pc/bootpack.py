#!/usr/bin/env python3
"""Build boot picture packs from your own CIC flash backup.

  python bootpack.py FS0.IMG OUT [PICTURE | FOLDER ...]

FS0.IMG  the 128 MiB flash backup of your unit (only read)
OUT      gets unit/ and stock/ (the original) and one folder per picture
PICTURE  any image, any size. The file name becomes the pack name
FOLDER   all eva_splash_*.png in it (NBT pictures)

Pack layout: docs/pack-format.md. Image layout and checksums: docs/research-flash.md.
"""
import argparse
import hashlib
import io
import os
import re
import struct
from pathlib import Path
from typing import NamedTuple

import lzo
from PIL import Image, ImageOps

FLASH_SIZE = 0x8000000
FPGA, FPGA_COPY, SECTOR = 0x40000, 0x100000, 0x40000
BOOT, ROOT, EMERGENCY = 0x280000, 0x740000, 0x6DC0000
START, END = 0x680000, 0x740000  # the only flash range a pack may change
SPLASH = {"etc/splash_wide.png": (1280, 480), "etc/splash_narrow.png": (800, 480)}
# What the flasher compares but never writes, cut at partition starts so that plain cat/cmp can do it.
UNIT = {"fs0p0-head.bin": (0, FPGA), "fs0p0-tail.bin": (FPGA + SECTOR, 0x1C0000),
        "fs0p2-head.bin": (BOOT, START), "fs0p4.bin": (0x6D80000, 0x72C0000)}
# NBT picture number, or number_variant where the 800x480 one shows something else
NBT = {"00_001": "bmw-connecteddrive", "00": "bmw-dark", "01": "bmw-m", "02": "alpina", "03_001": "bmw-i",
       "03": "blue-glow", "04": "mini-green", "05": "black", "06": "horizon", "07": "mini-jcw", "08": "mini",
       "09": "horizon-dark", "0b": "mini-gp"}


class Refused(Exception):
    pass


class BootImage(NamedTuple):
    startup: int   # where the compressed stream starts
    end: int       # where it ends (zero length word)
    stored: int    # whole image, with trailer
    mark: int      # 1 application, 3 emergency
    chunks: list   # compressed chunks
    ifs: bytes     # unpacked file system


def word_sum(data):
    return sum(struct.unpack(f"<{len(data) // 4}I", data)) & 0xFFFFFFFF


def checksum(data):
    """The 4 bytes that make the sum of all 32-bit words zero."""
    return struct.pack("<I", -word_sum(data) & 0xFFFFFFFF)


def unpack(flash, base):
    """Parse one boot image and check all three of its checksums."""
    def need(ok, what):
        if not ok:
            raise Refused(f"boot image at {base:#x}: {what}")

    need(flash[base:base + 7] == b"\xeb\x7e\xff\x00\x01\x00\x09", "not the expected QNX image (LZO)")
    startup, stored = struct.unpack_from("<II", flash, base + 32)
    ifs_size, = struct.unpack_from("<I", flash, base + 44)
    need(0x100 < startup < stored < 0x540000 and not (startup | stored | ifs_size) % 4, "bad sizes")
    image = flash[base:base + stored]
    need(word_sum(image[:startup]) == 0, "startup checksum")
    need(word_sum(image[startup:]) == 0, "stored image checksum")
    chunks, ifs, p = [], [], startup
    while n := int.from_bytes(image[p:p + 2], "big"):
        chunks.append(image[p + 2:p + 2 + n])
        p += 2 + n
        need(p + 6 <= stored, "compressed data runs past the end")
        try:
            ifs.append(lzo.decompress(chunks[-1], False, 0x10000))
        except lzo.error as e:
            raise Refused(f"boot image at {base:#x}: {e}") from None
    ifs = b"".join(ifs)
    need(len(ifs) == ifs_size and ifs[:7] == b"imagefs", "unpacked size")
    need(word_sum(ifs) == 0, "file system checksum")
    return BootImage(startup, p, stored, flash[base + 0x47] >> 4, chunks, ifs)


def files(ifs):
    """{path: (offset, size)} of the regular files."""
    end, p = struct.unpack_from("<II", ifs, 12)
    found = {}
    while p < end and (n := int.from_bytes(ifs[p:p + 2], "little")):
        mode, = struct.unpack_from("<I", ifs, p + 8)
        if mode & 0o170000 == 0o100000:
            found[ifs[p + 32:p + n].split(b"\0")[0].decode()] = struct.unpack_from("<II", ifs, p + 24)
        p += n
    return found


def check_splash(name, data):
    """The original must be the PNG we know. Data after IEND is how a picture of this tool looks."""
    p = 33
    if data[:29] != b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR" + struct.pack(">II5B", *SPLASH[name], 8, 2, 0, 0, 0):
        raise Refused(f"{name} is not the expected 8-bit RGB PNG")
    while data[p + 4:p + 8] != b"IEND":
        if p + 12 > len(data):
            raise Refused(f"{name} is damaged")
        p += 12 + int.from_bytes(data[p:p + 4], "big")
    if p + 12 != len(data):
        raise Refused(f"{name} has data after its end: this unit was already changed, use the backup from before that")


def check_flash(flash):
    """Refuse a backup that is not a healthy CIC HIGH flash, recovery system included."""
    if len(flash) != FLASH_SIZE:
        raise Refused("the backup must be exactly 128 MiB")
    if flash[FPGA:FPGA + 4] != b".HDG" or flash[FPGA:FPGA_COPY] != flash[FPGA_COPY:0x1C0000]:
        raise Refused("the FPGA image and its recovery copy are not valid and equal")
    if flash[ROOT:ROOT + 7] != b"imagefs":
        raise Refused(f"no root file system at {ROOT:#x}")
    boot = unpack(flash, BOOT)
    if boot.mark != 1 or unpack(flash, EMERGENCY).mark != 3:
        raise Refused("the normal or the emergency boot image has the wrong mark")
    where = files(boot.ifs)
    for name in SPLASH:
        at, size = where.get(name, (0, 0))
        check_splash(name, boot.ifs[at:at + size])


def fit_canvas(picture, size):
    """Scale to fit and centre on black. A new image, so no metadata gets into the PNG."""
    picture = ImageOps.exif_transpose(picture).convert("RGBA")
    picture = ImageOps.contain(picture, size, Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", size, "black")
    canvas.alpha_composite(picture, ((size[0] - picture.width) // 2, (size[1] - picture.height) // 2))
    return canvas.convert("RGB")


def make_png(canvas, limit):
    """8-bit RGB PNG, like the original. Colours get rounded more coarsely, then detail is dropped, until it fits."""
    for shrink in (1, 2, 4, 8, 16):
        if shrink > 1:
            small = canvas.resize((canvas.width // shrink, canvas.height // shrink), Image.Resampling.LANCZOS)
            canvas = small.resize(canvas.size, Image.Resampling.BICUBIC)
        for step in (1, 2, 3, 4, 5, 6, 8, 10, 12, 16):
            out = io.BytesIO()
            rounded = canvas.point([min(255, (v + step // 2) // step * step) for v in range(256)] * 3)
            rounded.save(out, "PNG", optimize=True)
            if out.tell() <= limit:
                return out.getvalue()
    raise Refused("the picture cannot be made small enough")


def pack_stream(old, ifs):
    """Compress ifs in the old chunk sizes. Unchanged chunks keep their bytes."""
    out, p = [], 0
    for chunk in old.chunks:
        n = len(lzo.decompress(chunk, False, 0x10000))
        if ifs[p:p + n] != old.ifs[p:p + n]:
            chunk = lzo.compress(ifs[p:p + n], 9, False)  # LZO1X-999, what BMW used
            if len(chunk) > 0xFFFF:
                raise Refused("a compressed chunk is too long for its length field")
        out.append(struct.pack(">H", len(chunk)) + chunk)
        p += n
    return b"".join(out)


def patch(flash, picture):
    """The new content of START..END with this picture as wide and narrow splash."""
    old = unpack(flash, BOOT)
    if BOOT + old.stored > ROOT:
        raise Refused("the boot image runs into the root file system")
    where = files(old.ifs)
    if not SPLASH.keys() <= where.keys():
        raise Refused("no splash pictures in the boot image")
    room = old.end - old.startup
    canvases = {name: fit_canvas(picture, size) for name, size in SPLASH.items()}
    # Packed picture data grows a little in LZO, so a full-size PNG can be some bytes too long.
    # At least one zero follows the PNG, so check_splash() always recognises a dump with our picture.
    for margin in range(1, 0x10000, 1024):
        ifs = bytearray(old.ifs)
        for name, canvas in canvases.items():
            at, size = where[name]
            ifs[at:at + size] = make_png(canvas, size - margin).ljust(size, b"\0")
        ifs[-4:] = checksum(ifs[:-4])
        stream = pack_stream(old, bytes(ifs))
        if len(stream) <= room:
            break
    else:
        raise Refused("the compressed image would be longer than the original")
    body = stream.ljust(old.stored - old.startup - 4, b"\0")
    new = bytearray(flash[BOOT:ROOT])
    new[old.startup:old.stored] = body + checksum(body)

    # Check the result as if it came from a unit.
    if len(new) != ROOT - BOOT or new[:START - BOOT] != flash[BOOT:START]:
        raise Refused(f"the change does not stay inside {START:#x}..{END - 1:#x}")
    if unpack(bytes(new), 0).ifs != ifs:
        raise Refused("internal error: the new image does not unpack to the expected data")
    return bytes(new[START - BOOT:])


def pack_name(path, size):
    nbt = re.fullmatch(r"eva_splash_0x(\w\w)_0x0_0x(\w+)_0x00", path.stem)
    motif = nbt and (NBT.get(f"{nbt[1]}_{nbt[2]}") or NBT.get(nbt[1]))
    if motif:
        return f"{motif}-{size[0]}x{size[1]}"
    name = re.sub(r"[^a-z0-9]+", "-", path.stem.lower()).strip("-")
    if name in ("", "unit", "stock"):
        raise Refused(f"{path.name}: please rename the file, its name cannot be a pack name")
    return name


def write(path, data):
    with open(path, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if path.read_bytes() != data:
        raise Refused(f"{path} reads back different from what was written")


def write_pack(folder, flash, patched):
    folder.mkdir(parents=True, exist_ok=True)
    manifest = folder / "manifest.txt"
    manifest.unlink(missing_ok=True)  # written last: a pack without it is incomplete
    text = f"format=1\nname={folder.name}\n"
    for part, data in (("original", flash[START:END]), ("patched", patched), ("fpga", flash[FPGA:FPGA + SECTOR])):
        write(folder / f"{part}.bin", data)
        text += f"{part}_sha256={hashlib.sha256(data).hexdigest()}\n"
    write(folder / "patched.chk", patched)  # the unit has no hash tool: it compares the two copies
    write(manifest, text.encode())


def build(backup, out, sources):
    flash = backup.read_bytes()
    check_flash(flash)
    pictures = {}
    for source in sources or [Path(__file__).resolve().parent.parent / "bootscreens" / "nbt"]:
        paths = sorted(source.glob("eva_splash_*.png")) if source.is_dir() else [source]
        if not paths:
            raise Refused(f"no eva_splash_*.png in {source}")
        for path in paths:
            with Image.open(path) as picture:
                name = pack_name(path, picture.size)
            if name in pictures:
                raise Refused(f"{path.name} and {pictures[name].name} would both be called {name}")
            pictures[name] = path
    unit = out / "unit"
    parts = {unit / name: flash[a:b] for name, (a, b) in UNIT.items()}
    saved = {**parts, out / "stock" / "original.bin": flash[START:END]}
    if any(p.exists() and p.read_bytes() != data for p, data in saved.items()):
        raise Refused(f"{out} holds packs of another unit or backup, use an empty folder")
    unit.mkdir(parents=True, exist_ok=True)
    for path, data in parts.items():
        write(path, data)
    write_pack(out / "stock", flash, flash[START:END])
    # the FPGA sector with an empty tag: the flasher writes it first and the tag last (docs/flasher.md)
    write(out / "stock" / "fpga-notag.bin", b"\xff" * 4 + flash[FPGA + 4:FPGA + SECTOR])
    print("stock")
    for name, path in pictures.items():
        with Image.open(path) as picture:
            write_pack(out / name, flash, patch(flash, picture))
        print(name)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("backup", type=Path, metavar="FS0.IMG")
    parser.add_argument("out", type=Path, metavar="OUT")
    parser.add_argument("sources", type=Path, nargs="*", metavar="PICTURE")
    args = parser.parse_args(argv)
    try:
        build(args.backup, args.out, args.sources)
    except (Refused, OSError) as e:
        raise SystemExit(f"error: {e}")


if __name__ == "__main__":
    main()
