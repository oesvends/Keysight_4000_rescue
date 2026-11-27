"""Parse a Windows CE 6 B000FF ROM image (nk.bin): ROMHDR, modules (TOC) and files."""
import bisect, struct

ROMHDR_FMT = '<17IHHIII'
ROMHDR_NAMES = ('dllfirst dlllast physfirst physlast nummods ulRAMStart ulRAMFree ulRAMEnd '
                'ulCopyEntries ulCopyOffset ulProfileLen ulProfileOffset numfiles ulKernelFlags '
                'ulFSRamPercent ulDrivglobStart ulDrivglobLen usCPUType usMiscFlags pExtensions '
                'ulTrackingStart ulTrackingLen').split()
TOC_FMT = '<IQIIIII'      # attr, ftime, size, name, e32, o32, load
FILE_FMT = '<IQIIII'      # attr, ftime, realsize, compsize, name, load
O32_FMT = '<6I'           # vsize, rva, psize, dataptr, realaddr, flags
E32_FMT = '<HHIIHHIIIIIII'  # objcnt, flags, entry, vbase, ssmaj, ssmin, stackmax, vsize, s14rva, s14size, timestamp?, ...
ROM_EXTRA = 9


class Rom:
    def __init__(self, path):
        b = open(path, 'rb').read()
        assert b[:7] == b'B000FF\n'
        self.start, self.length = struct.unpack_from('<II', b, 7)
        p = 15
        self.recs = []
        while True:
            a, l, _ = struct.unpack_from('<III', b, p); p += 12
            if a == 0:
                self.entry = l
                break
            self.recs.append((a, l, p)); p += l
        self.recs.sort()
        self.addrs = [r[0] for r in self.recs]
        self.b = b

    def read(self, va, n):
        """Read n bytes at va; gaps between records read as zeros."""
        out = bytearray(n)
        i = max(bisect.bisect_right(self.addrs, va) - 1, 0)
        while i < len(self.recs) and n:
            a, l, o = self.recs[i]
            if a >= va + n:
                break
            lo, hi = max(a, va), min(a + l, va + n)
            if lo < hi:
                out[lo - va:hi - va] = self.b[o + lo - a:o + hi - a]
            i += 1
        return bytes(out)

    def u32(self, va):
        return struct.unpack('<I', self.read(va, 4))[0]

    def cstr(self, va):
        s = self.read(va, 260)
        return s.split(b'\0', 1)[0].decode('latin-1')

    def romhdr(self):
        assert self.read(self.start + 0x40, 4) == b'ECEC'
        self.toc = self.u32(self.start + 0x44)
        v = struct.unpack(ROMHDR_FMT, self.read(self.toc, struct.calcsize(ROMHDR_FMT)))
        return dict(zip(ROMHDR_NAMES, v))

    def entries(self):
        h = self.romhdr()
        p = self.toc + struct.calcsize(ROMHDR_FMT)
        mods = []
        for _ in range(h['nummods']):
            attr, ft, size, name, e32, o32, load = struct.unpack(TOC_FMT, self.read(p, 32))
            mods.append(dict(attr=attr, ftime=ft, size=size, name=self.cstr(name),
                             e32=e32, o32=o32, load=load))
            p += 32
        files = []
        for _ in range(h['numfiles']):
            attr, ft, real, comp, name, load = struct.unpack(FILE_FMT, self.read(p, 28))
            files.append(dict(attr=attr, ftime=ft, real=real, comp=comp,
                              name=self.cstr(name), load=load))
            p += 28
        return h, mods, files
