"""Windows CE ROM compression (CEDecompressROM) container.

Container (observed):
  u24 uncompressed size
  u24 block end offset (relative to container start) for each 4 KiB output block
  blocks: u32 0x10 (header size), u32 usize, u32 csize, u32 usize, then csize bytes of codec data
"""
import struct
from lzx import LzxDecoder

BLOCK = 0x1000


def u24(b, p):
    return b[p] | (b[p + 1] << 8) | (b[p + 2] << 16)


def decode_block(blk):
    """One 4 KiB block: u32 window_bits, u32 total out, then (u32 csize, u32 usize, data)*."""
    wbits, total = struct.unpack_from('<II', blk, 0)
    dec = LzxDecoder(wbits)
    p = 8
    out = bytearray()
    while p < len(blk):
        cs, us = struct.unpack_from('<II', blk, p)
        p += 8
        out += dec.decompress(blk[p:p + cs], us)
        p += cs
    if len(out) != total:
        raise ValueError(f'block decoded {len(out)} of {total}')
    return out


def decompress(buf, expected=None):
    """Decode a CEDecompressROM container (block size 4 KiB).

    Per the kernel's DecompressROM: the u24 table has one entry per block after the size;
    entry k is the end offset of block k-1 / start of block k (entry 0 is the size itself,
    and the first block starts right after the table).
    """
    total = u24(buf, 0)
    nblk = (total - 1 >> 12) + 1 if total else 0
    ends = [u24(buf, 3 + 3 * i) for i in range(nblk)]
    p = 3 + 3 * nblk
    out = bytearray()
    for e in ends:
        out += decode_block(buf[p:e])
        p = e
    if expected is not None and len(out) != expected:
        raise ValueError(f'decoded {len(out)} bytes, expected {expected}')
    return bytes(out)
