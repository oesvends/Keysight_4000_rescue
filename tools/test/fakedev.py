"""Simulated P500 boot loader (pboot) for testing ceboot.py without a scope.

Plays the device side of menu option 'd': sends BOOTME broadcasts, accepts a TFTP
write of "boot.bin" (blksize 512..1024), then waits for EDBG JUMPIMG and echoes it
with flags = 5. Optionally drops a fraction of packets in both directions.
Prints the size and SHA-256 of what it received, so it can be compared with the image.

Run the device and the host on different local ports (both default to 980 on a real setup):

    python tools/test/fakedev.py --dev-port 9800 --host-port 9801 --drop 0.01
    python tools/ceboot.py nk.bin --port 9801 --dev-port 9800

Listens on 127.0.0.1 only.
"""
import argparse, hashlib, random, socket, struct, time

ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
ap.add_argument('--dev-port', type=int, default=9800, help='port the fake device listens on')
ap.add_argument('--host-port', type=int, default=9801, help='port ceboot.py listens on')
ap.add_argument('--drop', type=float, default=0.0, help='fraction of packets to lose (0..1)')
a = ap.parse_args()

s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
s.bind(('127.0.0.1', a.dev_port))
s.settimeout(0.5)


def rf(n):
    while True:
        try:
            return s.recvfrom(n)
        except ConnectionResetError:  # Windows: ICMP port unreachable
            pass


# EDBG admin BOOTME: header, version 2.0, MAC, IP, platform id, device name
boot = (b'EDBG' + bytes([0xFF, 1, 0, 0]) + bytes([2, 0]) + bytes.fromhex('0030d3000001')
        + socket.inet_aton('127.0.0.1') + b'SH600'.ljust(16, b'\0') + b'P500dev'.ljust(16, b'\0'))
host = None
while not host:
    s.sendto(boot, ('127.0.0.1', a.host_port))
    try:
        pkt, host = rf(4096)
    except socket.timeout:
        continue
op = struct.unpack_from('>H', pkt)[0]
f = pkt[2:].split(b'\0')
assert op == 2 and f[0].lower() == b'boot.bin' and f[1] == b'octet', pkt
bs = 512
if len(f) > 3 and f[2] == b'blksize':
    v = int(f[3])
    assert 512 <= v <= 1024
    bs = v
    s.sendto(b'\x00\x06blksize\x00' + str(v).encode() + b'\x00', host)
else:
    s.sendto(b'\x00\x04\x00\x00', host)

data = bytearray()
blk = 0
done = False
while not done:
    try:
        pkt, addr = rf(4096)
    except socket.timeout:
        continue
    if random.random() < a.drop:
        continue  # lose incoming packet
    op, b = struct.unpack_from('>HH', pkt)
    if op == 3:
        if b == ((blk + 1) & 0xFFFF):
            data += pkt[4:]
            blk += 1
            if len(pkt) - 4 < bs:
                done = True
        if random.random() < a.drop:
            continue  # lose the ACK
        s.sendto(struct.pack('>HH', 4, b), addr)
print('fake: received', len(data), 'bytes in', blk, 'blocks, sha256', hashlib.sha256(data).hexdigest(), flush=True)

end = time.time() + 20
while time.time() < end:
    try:
        pkt, addr = rf(4096)
    except socket.timeout:
        continue
    if pkt[:4] == b'EDBG' and len(pkt) >= 8 and pkt[7] == 2:
        if random.random() < a.drop:
            continue
        r = bytearray(pkt[:8])
        r[5] = 5
        s.sendto(bytes(r), addr)
        print('fake: got JUMPIMG', flush=True)
        break
    elif pkt[:2] == b'\x00\x03':  # host still resending the last block
        s.sendto(struct.pack('>HH', 4, struct.unpack_from('>H', pkt, 2)[0]), addr)
