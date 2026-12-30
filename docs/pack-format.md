# Pack format 1

`pc/bootpack.py` writes one folder that goes on the stick. It holds BMW data from your own unit: do not share it.

```
OUT/
  unit/                 only to compare, never written to flash
    fs0p0-head.bin      0x0000000..0x003ffff  start of fs0p0 (IPL), up to the FPGA sector
    fs0p0-tail.bin      0x0080000..0x01bffff  rest of fs0p0 (rest of the FPGA image, its recovery copy)
    fs0p2-head.bin      0x0280000..0x067ffff  start of fs0p2, up to the splash sectors
    fs0p4.bin           0x6d80000..0x72bffff  whole partition fs0p4 (emergency system)
  stock/                the original picture; same files as every other pack
  <name>/
    manifest.txt        written last: a pack without it is incomplete
    original.bin        0x0680000..0x073ffff  786432 bytes, what the unit has now if it is stock
    patched.bin         0x0680000..0x073ffff  786432 bytes, what to write (in stock/ equal to original.bin)
    patched.chk         second copy of patched.bin, to detect a damaged stick
    fpga.bin            0x0040000..0x007ffff  262144 bytes, FPGA sector: erased to arm the recovery, then written back
    fpga-notag.bin      stock/ only: fpga.bin with its first 4 bytes 0xff. Written first, the 4 bytes `.HDG` last
```

Addresses are chip offsets in `/dev/fs0`. All ranges are whole 256 KiB erase sectors.

`manifest.txt` is ASCII, LF line ends, `key=value`, no spaces or quotes, always in this order:

```
format=1
name=bmw-m-1280x480
original_sha256=<64 hex digits>
patched_sha256=<64 hex digits>
fpga_sha256=<64 hex digits>
```

`name` equals the folder name and has only `a-z`, `0-9` and `-`. `unit` is never a pack name. Refuse an unknown `format`.

## Notes for the flasher

- **The unit has no hash tool.** The flash backup (not the hard disk) was searched: no sha256sum, md5sum, cksum, openssl or dd. The hashes are
  for the PC. On the unit compare bytes with `/mnt/EFS_RO/opt/bin/cmp`. The emergency system has its own `/opt/bin/cmp`.
- The firmware's `cmp` has no skip option, so a range in the middle of the flash cannot be compared directly. The files are cut so
  that joining them gives the start of a partition: `fs0p2-head.bin` + `original.bin` (or `patched.bin`) = the first 0x4c0000
  bytes of `/dev/fs0p2`. Its strings say it prints `cmp: EOF on <file>` when the shorter file matched up to its end, which
  would tell "same start" from "different". It does, but a read error looks the same, so `car/flash.sh` does not rely on it (flasher.md).
- **Check `fpga.bin` before erasing anything:** `fs0p0-head.bin` + `fpga.bin` + `fs0p0-tail.bin` must be equal to all of `/dev/fs0p0`.
  This proves the copy that is written back later, and the recovery copy at 0x100000.
- **Check `patched.bin` before erasing anything:** copy `patched.bin` and `patched.chk` to the hard disk, compare the two copies there,
  and write from the hard disk. If they differ, the stick or the copy is damaged: refuse.
- **At least one pack besides `stock` must be on the stick at the first run.** The flasher takes the second copy of `fpga.bin` from it: the
  one in `stock/` has no other copy to compare with. Later runs use the originals saved on the hard disk.
- For a restore, `stock/` is a pack like any other. Its `original.bin`, `patched.bin` and `patched.chk` are all equal.
- `fs0p4.bin` covers its partition, so a plain `cmp` works. The start of fs0p4 is computed from the partition
  sizes, not read from the unit.
- A unit that already has another pack does not match `original.bin`. It matches that pack's `patched.bin`. The rest
  (`unit/`, `fpga.bin`) must match in every case.
- All packs in one folder come from the same backup; the builder refuses to mix. It also refuses if `stock/original.bin` differs
  from the backup, so a dump taken after flashing cannot replace the saved original.

## What the builder guarantees

- The splash pictures in the backup look original: 8-bit RGB PNG of the right size with nothing after the end of the PNG. This is how a dump of
  an already flashed unit is refused with an empty output folder too. **Limit:** a picture that another tool
  put there without data after the end is not recognised. Always use the backup from before the first change, and keep it.
- Every file is read back and compared before the manifest is written. The PC may answer from its cache, so this does not prove the
  stick itself; `patched.chk` and the comparisons on the unit do that.
- The backup is a full 128 MiB dump, all checksums of the normal and the emergency image are right, and the FPGA image equals its recovery copy.
- Outside `etc/splash_wide.png` and `etc/splash_narrow.png` every unpacked file is unchanged; only the file system checksum changes with them.
- Pictures are 8-bit RGB PNG without extra chunks, 1280x480 and 800x480, followed by one or more zeros up to the old file size.
- The compressed stream is not longer than the old one. Zeros fill the gap, so the end mark and the trailer stay in place.
- The finished image is unpacked and checked again before a pack is written.
