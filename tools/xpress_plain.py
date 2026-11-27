"""MS-XCA plain LZ77 ("Xpress") decompressor, used to probe the XPRS container."""
import struct, sys


def decompress(src, pos, out_limit, prefix=b""):
    out = bytearray(prefix); out_limit += len(prefix)
    n = len(src)
    last_half = None  # position of the shared nibble byte for length extension
    while pos < n and len(out) < out_limit:
        if pos + 4 > n:
            break
        flags = struct.unpack_from('<I', src, pos)[0]
        pos += 4
        for bit in range(31, -1, -1):
            if len(out) >= out_limit or pos >= n:
                return out[len(prefix):], pos
            if not (flags >> bit) & 1:
                out.append(src[pos]); pos += 1
                continue
            tok = struct.unpack_from('<H', src, pos)[0]; pos += 2
            off = (tok >> 3) + 1
            ln = tok & 7
            if ln == 7:
                if last_half is None:
                    ln = src[pos] & 0xF
                    last_half = pos; pos += 1
                else:
                    ln = src[last_half] >> 4
                    last_half = None
                if ln == 15:
                    ln = src[pos]; pos += 1
                    if ln == 255:
                        ln = struct.unpack_from('<H', src, pos)[0]; pos += 2
                        if ln == 0:
                            ln = struct.unpack_from('<I', src, pos)[0]; pos += 4
                        ln -= 22
                    ln += 15
                ln += 7
            ln += 3
            if off > len(out):
                raise ValueError(f'bad offset {off} at out {len(out)} src {pos}')
            for _ in range(ln):
                out.append(out[-off])
    return out[len(prefix):], pos


if __name__ == '__main__':
    d = open(sys.argv[1], 'rb').read()
    start = int(sys.argv[2], 0)
    lim = int(sys.argv[3], 0)
    out, p = decompress(d, start, lim)
    print('out', len(out), 'consumed to', hex(p))
    sys.stdout.buffer.write(bytes(out[:160]).hex(' ', 16).encode() + b'\n')
