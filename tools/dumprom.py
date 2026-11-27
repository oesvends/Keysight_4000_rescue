"""Extract modules (rebuilt as PE files) and files from a Windows CE 6 nk.bin (B000FF).

usage: python dumprom.py <nk.bin> <outdir>
"""
import os, struct, sys, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cerom import Rom, O32_FMT
import cecompress

IMAGE_SCN_COMPRESSED = 0x2000
FILE_ATTRIBUTE_COMPRESSED = 0x800
FILE_ALIGN = 0x200
SECT_ALIGN = 0x1000


def align(x, a):
    return (x + a - 1) & ~(a - 1)


def section_name(flags, rva, e32u):
    if rva == e32u[2][0] and e32u[2][0]:
        return b'.rsrc'
    if rva == e32u[3][0] and e32u[3][0]:
        return b'.pdata'
    if rva == e32u[5][0] and e32u[5][0]:
        return b'.reloc'
    if flags & 0x20:
        return b'.text'
    if flags & 0x80:
        return b'.bss'
    if flags & 0x80000000:
        return b'.data'
    return b'.rdata'


def rebuild_pe(rom, mod):
    e = rom.read(mod['e32'], 0x70)
    (objcnt, imageflags, entry, vbase, ssmaj, ssmin, stackmax, vsize,
     s14rva, s14size, timestamp) = struct.unpack_from('<HHIIHHIIIII', e, 0)
    units = [struct.unpack_from('<II', e, 0x24 + 8 * i) for i in range(9)]
    subsys = struct.unpack_from('<H', e, 0x6c)[0]

    secs = []
    for i in range(objcnt):
        vs, rva, ps, dp, ra, fl = struct.unpack(O32_FMT, rom.read(mod['o32'] + 24 * i, 24))
        raw = rom.read(dp, ps) if ps else b''
        if fl & IMAGE_SCN_COMPRESSED and ps:
            raw = cecompress.decompress(raw)
            fl &= ~IMAGE_SCN_COMPRESSED
        # ROM may store psize > vsize or vice versa; keep what is backed by data
        raw = raw[:max(vs, 0)] if vs and len(raw) > vs else raw
        secs.append(dict(vs=vs, rva=rva, raw=raw, flags=fl, realaddr=ra))

    hdr_size = align(0x40 + 4 + 20 + 224 + 40 * len(secs), FILE_ALIGN)
    out = bytearray(hdr_size)
    # DOS header
    out[0:2] = b'MZ'
    struct.pack_into('<I', out, 0x3c, 0x40)
    pe = 0x40
    out[pe:pe + 4] = b'PE\0\0'
    machine = rom.romhdr()['usCPUType']
    is_dll = bool(imageflags & 0x2000)
    struct.pack_into('<HHIIIHH', out, pe + 4, machine, len(secs), timestamp, 0, 0, 224, imageflags)
    opt = pe + 24
    code_size = sum(len(s['raw']) for s in secs if s['flags'] & 0x20)
    data_size = sum(len(s['raw']) for s in secs if not s['flags'] & 0x20)
    struct.pack_into('<HBBIIIIII', out, opt, 0x10b, 6, 0, code_size, data_size, 0, entry,
                     next((s['rva'] for s in secs if s['flags'] & 0x20), 0), 0)
    struct.pack_into('<IIIHHHHHHIIIIHHIIIIII', out, opt + 28,
                     vbase, SECT_ALIGN, FILE_ALIGN, ssmaj, ssmin, 0, 0, ssmaj, ssmin, 0,
                     vsize, hdr_size, 0, subsys, 0, stackmax, 0x1000, 0x100000, 0x1000, 0, 16)
    # data directories: CE e32 unit order matches PE order for the first 7
    for i, (rva, size) in enumerate(units[:7]):
        struct.pack_into('<II', out, opt + 96 + 8 * i, rva, size)
    st = opt + 224
    fp = hdr_size
    body = bytearray()
    for i, s in enumerate(secs):
        name = section_name(s['flags'], s['rva'], units)
        rawsize = align(len(s['raw']), FILE_ALIGN) if s['raw'] else 0
        struct.pack_into('<8sIIIIIIHHI', out, st + 40 * i, name, s['vs'], s['rva'],
                         rawsize, fp if rawsize else 0, 0, 0, 0, 0, s['flags'])
        body += s['raw'] + b'\0' * (rawsize - len(s['raw']))
        fp += rawsize
    return bytes(out + body), dict(vbase=hex(vbase), entry=hex(entry), sections=len(secs),
                                   dll=is_dll)


def main(src, outdir):
    rom = Rom(src)
    h, mods, files = rom.entries()
    os.makedirs(outdir, exist_ok=False)
    report = dict(romhdr={k: hex(v) for k, v in h.items()}, modules=[], files=[], errors=[])
    for m in mods:
        try:
            data, info = rebuild_pe(rom, m)
            open(os.path.join(outdir, m['name']), 'xb').write(data)
            report['modules'].append(dict(name=m['name'], size=len(data), **info))
        except Exception as ex:
            report['errors'].append(dict(name=m['name'], kind='module', error=str(ex)))
    for fe in files:
        try:
            raw = rom.read(fe['load'], fe['comp'])
            if fe['attr'] & FILE_ATTRIBUTE_COMPRESSED and fe['comp'] != fe['real']:
                raw = cecompress.decompress(raw, fe['real'])
            if len(raw) != fe['real']:
                raise ValueError(f'size {len(raw)} != {fe["real"]}')
            open(os.path.join(outdir, fe['name']), 'xb').write(raw)
            report['files'].append(dict(name=fe['name'], size=len(raw),
                                        compressed=bool(fe['attr'] & FILE_ATTRIBUTE_COMPRESSED)))
        except Exception as ex:
            report['errors'].append(dict(name=fe['name'], kind='file', error=str(ex)))
    json.dump(report, open(os.path.join(outdir, '_dumprom_report.json'), 'w'), indent=1)
    print(f"modules {len(report['modules'])}/{len(mods)}  files {len(report['files'])}/{len(files)}  "
          f"errors {len(report['errors'])}")


if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2])
