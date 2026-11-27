"""Decompress a Windows CE 'XPRS' container (as used by Keysight InfiniiVision nk.bin.comp).

Layout (observed):
  0x00  'XPRS'
  0x04  u32  total uncompressed size
  then repeated: u32 compressed_size, <compressed_size> bytes of MS-XCA plain LZ77,
  each chunk expanding to 64 KiB (last one to the remainder).
  A chunk whose compressed size equals its uncompressed size is treated as stored.
"""
import struct, sys
sys.path.insert(0, __file__.rsplit('\\', 1)[0].rsplit('/', 1)[0])
from xpress_plain import decompress

CHUNK = 0x10000


def unxprs(d):
    assert d[:4] == b'XPRS', 'not an XPRS file'
    total = struct.unpack_from('<I', d, 4)[0]
    pos = 8
    out = bytearray()
    chunks = 0
    while len(out) < total:
        raw = struct.unpack_from('<I', d, pos)[0]; pos += 4
        stored = bool(raw & 0x80000000)  # bit 31: chunk stored uncompressed
        sized = bool(raw & 0x40000000)   # bit 30: explicit u32 uncompressed size follows (final chunk)
        csize = raw & 0x3FFFFFFF
        want = min(CHUNK, total - len(out))
        if sized:
            want = struct.unpack_from('<I', d, pos)[0]
            # stream runs from after the size field to end of file (4 bytes past csize)
            part, used = decompress(d[pos + 4:], 0, want)
            if len(part) != want:
                raise ValueError(f'final chunk: got {len(part)} of {want} bytes')
            out += part
            pos += 4 + used
            chunks += 1
            break
        blob = d[pos:pos + csize]
        if stored or csize == want:
            part = blob
        else:
            part, used = decompress(blob, 0, want)
            if len(part) != want:
                raise ValueError(f'chunk {chunks}: got {len(part)} of {want} bytes')
            if used > csize or csize - used > 4:
                raise ValueError(f'chunk {chunks}: consumed {used} of {csize} bytes')
        out += part
        pos += csize
        chunks += 1
    return bytes(out), total, chunks, pos


def check_b000ff(b):
    assert b[:7] == b'B000FF\n', 'no B000FF signature'
    start, length = struct.unpack_from('<II', b, 7)
    p = 15
    recs = bad = 0
    entry = None
    while p + 12 <= len(b):
        addr, ln, chk = struct.unpack_from('<III', b, p); p += 12
        if addr == 0:
            entry = ln
            break
        data = b[p:p + ln]; p += ln
        if sum(data) & 0xFFFFFFFF != chk:
            bad += 1
        recs += 1
    return dict(image_start=hex(start), image_length=hex(length), records=recs,
                bad_checksums=bad, entry_point=hex(entry) if entry is not None else None,
                trailing_bytes=len(b) - p)


if __name__ == '__main__':
    src, dst = sys.argv[1], sys.argv[2]
    d = open(src, 'rb').read()
    out, total, chunks, end = unxprs(d)
    print(f'chunks={chunks} total={total} consumed={end} of {len(d)}')
    open(dst, 'xb').write(out)
    print(check_b000ff(out))
