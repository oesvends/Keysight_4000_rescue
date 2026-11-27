"""Pure-Python Microsoft LZX decoder (CAB flavour), as used by Windows CE ROM compression.

Follows the well-known LZX bitstream: 16-bit little-endian words read MSB-first,
verbatim / aligned / uncompressed blocks, pretree-delta-coded Huffman lengths,
repeated-offset cache R0..R2, and Intel E8 call translation.
"""

NUM_CHARS = 256
PRETREE_NUM = 20
ALIGNED_NUM = 8
NUM_SECONDARY = 249
MIN_MATCH = 2

EXTRA_BITS = []
POSITION_BASE = []
_j = 0
for _i in range(0, 52, 2):
    EXTRA_BITS += [_j, _j]
    if _i != 0 and _j < 17:
        _j += 1
_b = 0
for _i in range(52):
    POSITION_BASE.append(_b)
    _b += 1 << EXTRA_BITS[_i]

POS_SLOTS = {15: 30, 16: 32, 17: 34, 18: 36, 19: 38, 20: 42, 21: 50}


class LzxError(Exception):
    pass


class Bits:
    __slots__ = ('d', 'p', 'buf', 'n')

    def __init__(self, d):
        self.d, self.p, self.buf, self.n = d, 0, 0, 0

    def _fill(self):
        while self.n <= 16:
            d, p = self.d, self.p
            w = (d[p] | (d[p + 1] << 8)) if p + 1 < len(d) else 0
            self.p = p + 2
            self.buf |= w << (16 - self.n)
            self.n += 16

    def peek(self, k):
        if self.n < k:
            self._fill()
        return (self.buf >> (32 - k)) & ((1 << k) - 1)

    def drop(self, k):
        self.buf = (self.buf << k) & 0xFFFFFFFF
        self.n -= k

    def read(self, k):
        if k == 0:
            return 0
        if k > 16:
            hi = self.read(16)
            return (hi << (k - 16)) | self.read(k - 16)
        v = self.peek(k)
        self.drop(k)
        return v

    def align16(self):
        # discard bits up to the next 16-bit boundary
        self.drop(self.n % 16) if self.n % 16 else None


class Huff:
    """Canonical Huffman decoder (codes assigned MSB-first by length, then symbol)."""
    __slots__ = ('table', 'maxlen', 'lens')

    def __init__(self, lens):
        self.lens = lens
        maxlen = max(lens) if lens else 0
        self.maxlen = maxlen
        if maxlen == 0:
            self.table = None
            return
        table = [None] * (1 << maxlen)
        code = 0
        for L in range(1, maxlen + 1):
            for sym, l in enumerate(lens):
                if l != L:
                    continue
                start = code << (maxlen - L)
                end = (code + 1) << (maxlen - L)
                if end > len(table):
                    raise LzxError('over-subscribed Huffman table')
                v = (sym, L)
                for i in range(start, end):
                    table[i] = v
                code += 1
            code <<= 1
        self.table = table

    def decode(self, bits):
        if self.table is None:
            raise LzxError('empty Huffman table used')
        e = self.table[bits.peek(self.maxlen)]
        if e is None:
            raise LzxError('invalid Huffman code')
        bits.drop(e[1])
        return e[0]


class LzxDecoder:
    def __init__(self, window_bits):
        if window_bits not in POS_SLOTS:
            raise LzxError(f'bad window bits {window_bits}')
        self.wsize = 1 << window_bits
        self.main_elems = NUM_CHARS + POS_SLOTS[window_bits] * 8
        self.main_lens = [0] * self.main_elems
        self.len_lens = [0] * NUM_SECONDARY
        self.R = [1, 1, 1]
        self.header_read = False
        self.intel_filesize = 0
        self.intel_started = False
        self.block_type = 0
        self.block_remaining = 0
        self.out = bytearray()       # whole output history (acts as the window)
        self.frame_pos = 0

    def _read_lengths(self, bits, lens, first, last):
        pre = Huff([bits.read(4) for _ in range(PRETREE_NUM)])
        x = first
        while x < last:
            z = pre.decode(bits)
            if z == 17:
                y = bits.read(4) + 4
                lens[x:x + y] = [0] * y
                x += y
            elif z == 18:
                y = bits.read(5) + 20
                lens[x:x + y] = [0] * y
                x += y
            elif z == 19:
                y = bits.read(1) + 4
                z = pre.decode(bits)
                z = lens[x] - z
                if z < 0:
                    z += 17
                lens[x:x + y] = [z] * y
                x += y
            else:
                z = lens[x] - z
                if z < 0:
                    z += 17
                lens[x] = z
                x += 1
        if x > last:
            raise LzxError('length run overflow')

    def decompress(self, data, out_len):
        bits = Bits(data)
        out = self.out
        start = len(out)
        target = start + out_len
        R = self.R
        if not self.header_read:
            if bits.read(1):
                self.intel_filesize = (bits.read(16) << 16) | bits.read(16)
            self.header_read = True
        main = length = aligned = None
        while len(out) < target:
            if self.block_remaining == 0:
                if self.block_type == 3 and self.ublock_odd:
                    pass  # padding handled when uncompressed block ends
                self.block_type = bits.read(3)
                self.block_remaining = (bits.read(16) << 8) | bits.read(8)
                bt = self.block_type
                if bt == 2:
                    aligned = Huff([bits.read(3) for _ in range(ALIGNED_NUM)])
                if bt in (1, 2):
                    self._read_lengths(bits, self.main_lens, 0, 256)
                    self._read_lengths(bits, self.main_lens, 256, self.main_elems)
                    main = Huff(self.main_lens)
                    if self.main_lens[0xE8]:
                        self.intel_started = True
                    self._read_lengths(bits, self.len_lens, 0, NUM_SECONDARY)
                    length = Huff(self.len_lens) if any(self.len_lens) else None
                elif bt == 3:
                    self.intel_started = True
                    # realign: discard to 16-bit boundary (if already aligned, skip 16 bits)
                    if bits.n == 0:
                        bits._fill()
                    if bits.n > 16:
                        bits.p -= 2
                    bits.n = 0
                    bits.buf = 0
                    p = bits.p
                    R[0], R[1], R[2] = (int.from_bytes(data[p + 4 * i:p + 4 * i + 4], 'little')
                                        for i in range(3))
                    bits.p = p + 12
                    self.ublock_odd = self.block_remaining & 1
                else:
                    raise LzxError(f'bad block type {bt}')
                self._cur = (main, length, aligned)
            else:
                main, length, aligned = self._cur
            bt = self.block_type
            this_run = min(self.block_remaining, target - len(out))
            if bt == 3:
                p = bits.p
                out += data[p:p + this_run]
                bits.p = p + this_run
                self.block_remaining -= this_run
                if self.block_remaining == 0 and self.ublock_odd:
                    bits.p += 1
                continue
            end = len(out) + this_run
            while len(out) < end:
                sym = main.decode(bits)
                if sym < NUM_CHARS:
                    out.append(sym)
                    continue
                sym -= NUM_CHARS
                ml = sym & 7
                if ml == 7:
                    ml += length.decode(bits)
                ml += MIN_MATCH
                slot = sym >> 3
                if slot > 2:
                    if bt == 1:
                        if slot != 3:
                            eb = EXTRA_BITS[slot]
                            off = POSITION_BASE[slot] - 2 + bits.read(eb)
                        else:
                            off = 1
                    else:
                        eb = EXTRA_BITS[slot]
                        off = POSITION_BASE[slot] - 2
                        if eb > 3:
                            off += (bits.read(eb - 3) << 3) + aligned.decode(bits)
                        elif eb == 3:
                            off += aligned.decode(bits)
                        elif eb > 0:
                            off += bits.read(eb)
                        else:
                            off = 1
                    R[2], R[1], R[0] = R[1], R[0], off
                elif slot == 0:
                    off = R[0]
                elif slot == 1:
                    off = R[1]
                    R[1] = R[0]
                    R[0] = off
                else:
                    off = R[2]
                    R[2] = R[0]
                    R[0] = off
                pos = len(out)
                if off > pos:
                    raise LzxError(f'match offset {off} beyond output {pos}')
                if off >= ml:
                    out += out[pos - off:pos - off + ml]
                else:
                    for k in range(ml):
                        out.append(out[pos - off + k])
            over = len(out) - end
            self.block_remaining -= this_run + over if over > 0 else this_run
            if self.block_remaining < 0:
                # a match ran past the block end: LZX allows it only into the next block
                self.block_remaining = 0
        result = bytes(out[start:target])
        if len(out) > target:
            raise LzxError('decoded past requested length')
        return self._e8(result, start)

    def _e8(self, frame, frame_start):
        if not self.intel_started or len(frame) <= 10 or not self.intel_filesize:
            return frame
        b = bytearray(frame)
        fs = self.intel_filesize
        i = 0
        n = len(b) - 10
        while i < n:
            if b[i] != 0xE8:
                i += 1
                continue
            cur = frame_start + i
            a = int.from_bytes(b[i + 1:i + 5], 'little', signed=True)
            if -cur <= a < fs:
                rel = a - cur if a >= 0 else a + fs
                b[i + 1:i + 5] = (rel & 0xFFFFFFFF).to_bytes(4, 'little')
            i += 5
        return bytes(b)
