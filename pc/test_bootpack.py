"""python -m unittest discover -s pc
Set CIC_FS0 to a real FS0.IMG (and CIC_NBT to the NBT picture folder) to also run the round trip on real data."""
import contextlib
import hashlib
import io
import os
import random
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

import lzo
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import bootpack as b

SIZE = {"etc/splash_wide.png": (1280, 480), "etc/splash_narrow.png": (800, 480)}


def noise(size, seed=1):
    return Image.frombytes("RGB", size, random.Random(seed).randbytes(size[0] * size[1] * 3))


def png(img):
    f = io.BytesIO()
    img.save(f, "PNG")
    return f.getvalue()


def padded(data, size, rnd):
    """The same PNG made exactly size bytes long with a chunk before IEND, so that nothing follows IEND."""
    body = b"raNd" + rnd.randbytes(size - len(data) - 12)
    return data[:-12] + struct.pack(">I", len(body) - 4) + body + struct.pack(">I", zlib.crc32(body)) + data[-12:]


def splash_files(rnd):
    return [(n, padded(png(Image.new("RGB", s, (9, 9, 9))), cap, rnd)) for (n, s), cap in zip(SIZE.items(), (245617, 177297))]


def make_boot_image(files, mark):
    """A small QNX startup + LZO imagefs with the same structure as the unit's."""
    pos = 0x400
    entries, body = b"", b""
    for name, data in files:
        rec = struct.pack("<HHIIIIIII", 0, 0, 1, 0o100644, 0, 0, 0, pos + len(body), len(data)) + name.encode() + b"\0"
        rec += b"\0" * (-len(rec) % 4)
        entries += struct.pack("<H", len(rec)) + rec[2:]
        body += data
    body += b"\0" * (-len(body) % 4)
    size = pos + len(body) + 4
    ifs = struct.pack("<7sBIII", b"imagefs", 4, size, 92 + len(entries) + 4, 92).ljust(92, b"\0") + entries
    ifs = ifs.ljust(pos, b"\0") + body
    ifs += b.checksum(ifs)
    stream = b""
    for i in range(0, len(ifs), 0xF000):  # mkifs also uses 60 KiB chunks for data that does not compress
        c = lzo.compress(ifs[i:i + 0xF000], 9, False)
        stream += struct.pack(">H", len(c)) + c
    stream += b"\0\0"
    stream += b"\0" * (-len(stream) % 4)
    stream += b.checksum(stream)
    head = bytearray(0x200)
    struct.pack_into("<IHBB", head, 0, 0x00FF7EEB, 1, 9, 0)
    struct.pack_into("<II", head, 32, 0x200, 0x200 + len(stream))
    struct.pack_into("<I", head, 44, len(ifs))
    struct.pack_into("<HHI", head, 0x40, 0x8000, 8, mark << 28 | 0xBDE31)
    head[-4:] = b.checksum(bytes(head[:-4]))
    return bytes(head) + stream


def make_flash():
    rnd = random.Random(7)
    app = make_boot_image([("bin/filler", rnd.randbytes(0x410000)), *splash_files(rnd), ("etc/last", b"last" * 999)], 1)
    emergency = make_boot_image([("bin/flashit", rnd.randbytes(5000))], 3)
    flash = bytearray(b"\xff" * b.FLASH_SIZE)
    fpga = b".HDG" + rnd.randbytes(0xB0000)
    for at, data in ((0x40000, fpga), (0x100000, fpga), (0x280000, app), (0x740000, b"imagefs"), (0x6DC0000, emergency)):
        flash[at:at + len(data)] = data
    return bytes(flash)


class Checks:
    """Shared by the synthetic and the real image."""

    def check_patched(self, flash, patched):
        new = flash[:b.START] + patched + flash[b.END:]
        self.assertEqual(len(patched), 0xC0000)
        old_image, new_image = b.unpack(flash, b.BOOT), b.unpack(new, b.BOOT)  # unpack() checks all sums
        old, files = b.files(old_image.ifs), b.files(new_image.ifs)
        self.assertEqual(list(old), list(files))
        for name, (at, size) in files.items():
            self.assertEqual((at, size), old[name])
            data = new_image.ifs[at:at + size]
            if name in SIZE:
                self.check_png(data, SIZE[name])
                self.assertEqual(data[-1], 0)  # marks it as ours, an original ends with IEND
            else:
                self.assertEqual(data, old_image.ifs[at:at + size], name)
        self.assertLessEqual(new_image.end, old_image.end)
        self.assertFalse(any(new[b.BOOT + new_image.end:b.BOOT + old_image.end + 2]))
        tail = b.BOOT + old_image.stored
        self.assertEqual(new[tail:], flash[tail:])

    def check_png(self, data, size):
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        kinds, p = [], 8
        while kinds[-1:] != [b"IEND"]:
            n, kind = struct.unpack_from(">I4s", data, p)
            kinds.append(kind)
            if kind == b"IHDR":
                self.assertEqual(data[p + 8:p + 21], struct.pack(">II5B", *size, 8, 2, 0, 0, 0))
            p += 12 + n
        self.assertEqual(set(kinds), {b"IHDR", b"IDAT", b"IEND"})
        self.assertFalse(any(data[p:]))
        Image.open(io.BytesIO(data)).load()


class Synthetic(Checks, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.flash = make_flash()

    def corrupt(self, at, value=b"\x00"):
        f = bytearray(self.flash)
        f[at:at + len(value)] = value
        return bytes(f)

    def test_pictures(self):
        for name, pic in (("noise", noise((1000, 700))), ("flat", Image.new("RGB", (64, 64), "red")),
                          ("tiny", Image.new("L", (1, 1), 255)), ("alpha", Image.new("RGBA", (1280, 480), (255, 0, 0, 0)))):
            with self.subTest(name):
                self.check_patched(self.flash, b.patch(self.flash, pic))

    def test_letterbox_and_alpha(self):
        i = b.fit_canvas(Image.new("RGB", (100, 100), "white"), (1280, 480))
        self.assertEqual((i.size, i.getpixel((0, 0)), i.getpixel((640, 0)), i.getpixel((640, 479))),
                         ((1280, 480), (0, 0, 0), (255, 255, 255), (255, 255, 255)))
        i = b.fit_canvas(Image.new("RGBA", (800, 480), (255, 0, 0, 0)), (800, 480))
        self.assertEqual(i.getpixel((5, 5)), (0, 0, 0))

    def test_metadata_is_dropped(self):
        pic = noise((800, 480))
        pic.info.update(icc_profile=b"x" * 50, dpi=(72, 72), gamma=0.4)
        self.check_png(b.make_png(b.fit_canvas(pic, (800, 480)), 90000), (800, 480))

    def test_refuses_bad_backup(self):
        image = b.unpack(self.flash, b.BOOT)
        bad = {"short": self.flash[:-1], "magic": self.corrupt(0x280000), "startup sum": self.corrupt(0x280150, b"\1"),
               "stored sum": self.corrupt(b.BOOT + image.stored - 1, b"\x55"),
               "fpga": self.corrupt(0x40000), "fpga copy": self.corrupt(0x100010, b"\1\2\3\4"),
               "emergency": self.corrupt(0x6DC0000), "emergency data": self.corrupt(0x6DC0400, b"\1\2\3\4"),
               "root": self.corrupt(0x740000), "swapped marks": self.corrupt(0x280047, b"\x30")}
        for name, flash in bad.items():
            with self.subTest(name), self.assertRaises(b.Refused):
                b.check_flash(flash)
        b.check_flash(self.flash)

    def with_app(self, files):
        app = make_boot_image(files, 1)
        return self.flash[:b.BOOT] + app.ljust(b.END - b.BOOT, b"\xff") + self.flash[b.END:]

    def test_refuses_splash_outside_range(self):
        flash = self.with_app(splash_files(random.Random(1)))
        b.check_flash(flash)
        with self.assertRaisesRegex(b.Refused, "stay inside"):
            b.patch(flash, noise((10, 10)))

    def test_refuses_unexpected_splash(self):
        good = dict(splash_files(random.Random(1)))
        wide = "etc/splash_wide.png"
        for name, data in (("not png", b"GIF89a" * 99), ("cut", good[wide][:-12]), ("empty", b""),
                           ("size", good["etc/splash_narrow.png"]), ("palette", png(Image.new("P", (1280, 480)))),
                           ("data after IEND", good[wide] + b"\0")):
            with self.subTest(name), self.assertRaisesRegex(b.Refused, "splash_wide"):
                b.check_flash(self.with_app(list({**good, wide: data}.items())))

    def test_refuses_image_over_root(self):
        app = make_boot_image([("bin/filler", random.Random(1).randbytes(0x4C0000)), *splash_files(random.Random(1))], 1)
        flash = self.flash[:b.BOOT] + app + self.flash[b.BOOT + len(app):]
        with self.assertRaisesRegex(b.Refused, "root file system"):
            b.patch(flash, noise((10, 10)))

    def test_exif_rotation(self):
        pic = Image.new("RGB", (100, 50), "white")
        pic.getexif()[0x112] = 6  # shown as 50x100
        i = b.fit_canvas(pic, (800, 480))
        self.assertEqual((i.getpixel((400, 0)), i.getpixel((200, 240))), ((255, 255, 255), (0, 0, 0)))

    def test_already_flashed_dump(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            image, out = t / "FS0.IMG", t / "packs"
            image.write_bytes(self.flash)
            self.run_main(image, out)
            patched = b.patch(self.flash, Image.new("RGB", (9, 9), "red"))
            image.write_bytes(self.flash[:b.START] + patched + self.flash[b.END:])
            for folder in (out, t / "fresh"):
                with self.assertRaisesRegex(SystemExit, "after"):
                    self.run_main(image, folder)
            self.assertFalse((t / "fresh").exists())
            # even a dump whose splash looks original must not replace the saved original
            other = self.with_app([("bin/filler", random.Random(2).randbytes(0x410000)), *splash_files(random.Random(2))])
            image.write_bytes(self.flash[:b.START] + other[b.START:b.END] + self.flash[b.END:])
            with mock.patch.object(b, "check_flash"), self.assertRaisesRegex(SystemExit, "another unit"):
                self.run_main(image, out)
            self.assertEqual((out / "stock" / "original.bin").read_bytes(), self.flash[b.START:b.END])

    def test_write_error_leaves_no_manifest(self):
        real = Path.read_bytes
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            damaged = lambda p: real(p)[:-1] + b"?" if p.name == "patched.chk" else real(p)
            with mock.patch.object(Path, "read_bytes", damaged), self.assertRaisesRegex(b.Refused, "patched.chk"):
                b.write_pack(t / "x", self.flash, self.flash[b.START:b.END])
            self.assertFalse((t / "x" / "manifest.txt").exists())

    def run_main(self, *args):
        with contextlib.redirect_stdout(io.StringIO()):
            b.main([str(a) for a in args])

    def test_command_line(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / "FS0.IMG").write_bytes(self.flash)
            (t / "nbt").mkdir()
            noise((800, 480)).save(t / "nbt" / "eva_splash_0x01_0x0_0x001_0x00.png")
            noise((8, 8)).save(t / "nbt" / "eva_uview.png")
            noise((30, 20)).save(t / "My Pic_1.png")
            out = t / "packs"
            self.run_main(t / "FS0.IMG", out, t / "nbt", t / "My Pic_1.png")
            self.assertEqual(sorted(p.name for p in out.iterdir()), ["bmw-m-800x480", "my-pic-1", "stock", "unit"])
            for name in ("bmw-m-800x480", "my-pic-1", "stock"):
                raw = (out / name / "manifest.txt").read_bytes()
                self.assertNotIn(b"\r", raw)
                m = dict(line.split("=") for line in raw.decode().splitlines())
                self.assertEqual(list(m), ["format", "name", "original_sha256", "patched_sha256", "fpga_sha256"])
                self.assertEqual((m["format"], m["name"]), ("1", name))
                f = {k: (out / name / f"{k}.bin").read_bytes() for k in ("original", "patched", "fpga")}
                self.assertEqual((out / name / "patched.chk").read_bytes(), f["patched"])
                for k, data in f.items():
                    self.assertEqual(hashlib.sha256(data).hexdigest(), m[k + "_sha256"])
                self.assertEqual(f["original"], self.flash[0x680000:0x740000])
                self.assertEqual(f["fpga"], self.flash[0x40000:0x80000])
                self.assertEqual(f["patched"] == f["original"], name == "stock")
                self.check_patched(self.flash, f["patched"]) if name != "stock" else None
            self.assertEqual((out / "unit/fs0p0-head.bin").read_bytes() + (out / "stock/fpga.bin").read_bytes()
                             + (out / "unit/fs0p0-tail.bin").read_bytes(), self.flash[:0x1C0000])
            u = {p.name: p.read_bytes() for p in (out / "unit").iterdir()}
            self.assertEqual(u, {"fs0p0-head.bin": self.flash[:0x40000], "fs0p0-tail.bin": self.flash[0x80000:0x1C0000],
                                 "fs0p2-head.bin": self.flash[0x280000:0x680000],
                                 "fs0p4.bin": self.flash[0x6D80000:0x72C0000]})
            # packs of two units must not mix in one folder
            (t / "FS0.IMG").write_bytes(self.corrupt(0x10, b"\1"))
            with self.assertRaises(SystemExit):
                self.run_main(t / "FS0.IMG", out)

    def test_names(self):
        for bad in ("stock.png", "Unit.png", "---.png"):
            with self.assertRaises(b.Refused):
                b.pack_name(Path(bad), (1, 1))
        with tempfile.TemporaryDirectory() as t:
            for n in ("a b.png", "a_b.png"):
                noise((9, 9)).save(Path(t) / n)
            (Path(t) / "FS0.IMG").write_bytes(self.flash)
            with self.assertRaises(SystemExit):
                self.run_main(Path(t) / "FS0.IMG", Path(t) / "o", Path(t) / "a b.png", Path(t) / "a_b.png")
            self.assertFalse((Path(t) / "o").exists())


@unittest.skipUnless(os.environ.get("CIC_FS0"), "CIC_FS0 not set")
class RealBackup(Checks, unittest.TestCase):
    def test_round_trip(self):
        flash = Path(os.environ["CIC_FS0"]).read_bytes()
        b.check_flash(flash)
        old = b.unpack(flash, b.BOOT)
        self.assertEqual(b.pack_stream(old, old.ifs), flash[b.BOOT + old.startup:b.BOOT + old.end])
        for c in old.chunks:  # same compressor as BMW's mkifs
            self.assertEqual(lzo.compress(lzo.decompress(c, False, 0x10000), 9, False), c)
        pics = [noise((1280, 480)), Image.new("RGB", (5, 5), "blue")]
        pics += [Image.open(p) for p in sorted(Path(os.environ.get("CIC_NBT", "/none")).glob("eva_splash_*.png"))]
        for i, pic in enumerate(pics):
            with self.subTest(i):
                self.check_patched(flash, b.patch(flash, pic))


if __name__ == "__main__":
    unittest.main()
