"""py -3.13 -m unittest discover -s pc     No BMW data."""
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import bootpack as b
import build_stick as s
import test_bootpack as tb
import verify_stick as v


class Verify(unittest.TestCase):
    def test_damaged_stick(self):
        with tempfile.TemporaryDirectory() as t:
            t = Path(t)
            (t / 'FS0.IMG').write_bytes(tb.make_flash())
            tb.noise((64, 64)).save(t / 'pic.png')
            b.build(t / 'FS0.IMG', t / 'packs', [t / 'pic.png'])
            (t / 'menu').mkdir()
            for name in ('menu', 'restart'):
                (t / 'menu' / name).write_bytes(b'\x7fELF\x01\x01' + bytes(12) + b'\x2a\x00')
            s.build(t / 'packs', t / 'menu', t / 'stick')
            self.assertEqual(v.verify(t / 'stick', t / 'FS0.IMG'), ['pic', 'stock'])
            for name in ('copie_scr.sh', 'BOOTSCREEN/flash.sh', 'packs/unit/fs0p2-head.bin', 'packs/unit/fs0p4.bin',
                         'packs/stock/fpga.bin', 'packs/stock/fpga-notag.bin', 'packs/pic/patched.bin', 'packs/pic/original.bin'):
                with self.subTest(name):
                    path = t / 'stick' / name
                    good = path.read_bytes()
                    bad = bytearray(good)
                    bad[len(bad) // 2 if 'fs0p4' not in name else 0x40000 + 100] ^= 1
                    path.write_bytes(bad)
                    with self.assertRaises(b.Refused):
                        v.verify(t / 'stick')
                    path.write_bytes(good)
            # both copies changed alike: the unit would accept it, the hash does not
            for name in ('patched.bin', 'patched.chk'):
                path = t / 'stick' / 'packs' / 'pic' / name
                path.write_bytes(path.read_bytes()[:-1] + b'?')
            with self.assertRaisesRegex(b.Refused, 'damaged'):
                v.verify(t / 'stick')
            shutil.rmtree(t / 'stick')


if __name__ == '__main__':
    unittest.main()
