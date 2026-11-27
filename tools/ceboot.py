"""PC-side helper for the Windows CE Ethernet boot loader ("pboot") on the Agilent P500 board.

Does what Platform Builder does for menu option 'd' (Download from platform builder):
  1. wait for the device's BOOTME broadcast (UDP port 980, 'EDBG' admin packet, cmd 0)
  2. push the .bin image with TFTP: WRQ "boot.bin", mode octet, optional blksize option,
     to the device's TFTP server on UDP port 980
  3. send EDBG_CMD_JUMPIMG so the boot loader launches the image

Protocol details were taken from pboot_rel.bin (Oct 29 2015 build):
  - TFTP server: filename "boot.bin", "octet" only, only option understood is blksize
    (accepted range 512..1024; answers with OACK when the option is given, else ACK 0)
  - the device replies from port 980
  - JUMPIMG is accepted only from the host that did the TFTP download; the device
    answers by echoing the 8-byte EDBG header with flags = 5

The image is only placed in RAM: the boot loader writes to flash only for records whose
addresses are in flash, and nk.bin's records are all RAM (0x80361000...).

usage: python ceboot.py nk.bin [--ip DEVICE_IP] [--blksize 1024] [--bind HOST_IP]
"""
import argparse, os, socket, struct, sys, time

EDBG_ID = b'EDBG'
SVC_ADMIN = 0xFF
CMD_BOOTME, CMD_JUMPIMG = 0, 2
OP_WRQ, OP_DATA, OP_ACK, OP_ERROR, OP_OACK = 2, 3, 4, 5, 6


def log(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


def parse_bootme(pkt):
    if len(pkt) < 8 or pkt[:4] != EDBG_ID or pkt[4] != SVC_ADMIN or pkt[7] != CMD_BOOTME:
        return None
    d = pkt[8:]
    info = {}
    if len(d) >= 12:
        info['version'] = f'{d[0]}.{d[1]}'
        info['mac'] = ':'.join(f'{x:02x}' for x in d[2:8])
    if len(d) >= 28:
        info['platform'] = d[12:28].split(b'\0')[0].decode('ascii', 'replace')
    if len(d) >= 44:
        info['name'] = d[28:44].split(b'\0')[0].decode('ascii', 'replace')
    return info


def wait_bootme(sock, timeout):
    log('waiting for BOOTME from the scope (choose "d" in the boot loader menu)...')
    end = time.time() + timeout
    while time.time() < end:
        sock.settimeout(max(0.1, end - time.time()))
        try:
            pkt, addr = sock.recvfrom(2048)
        except socket.timeout:
            break
        except ConnectionResetError:  # Windows: ICMP port unreachable from an earlier send
            continue
        info = parse_bootme(pkt)
        if info is not None:
            log(f'BOOTME from {addr[0]}:{addr[1]}', info)
            return addr[0]
    raise SystemExit('no BOOTME received; check cabling, firewall (UDP 980 inbound) and that "d" was chosen')


def recv_from(sock, ip, timeout):
    """Receive one packet from the device IP; returns (pkt, port) or (None, None) on timeout."""
    end = time.time() + timeout
    while True:
        left = end - time.time()
        if left <= 0:
            return None, None
        sock.settimeout(left)
        try:
            pkt, addr = sock.recvfrom(4096)
        except socket.timeout:
            return None, None
        except ConnectionResetError:  # Windows: ICMP port unreachable from an earlier send
            continue
        if addr[0] == ip:
            return pkt, addr[1]


def tftp_put(sock, ip, port, data, blksize, retries, timeout):
    req = struct.pack('>H', OP_WRQ) + b'boot.bin\0octet\0'
    if blksize != 512:
        req += b'blksize\0' + str(blksize).encode() + b'\0'
    peer = None
    for attempt in range(retries):
        sock.sendto(req, (ip, port))
        pkt, p = recv_from(sock, ip, timeout)
        while pkt is not None and (len(pkt) < 2 or pkt[:4] == EDBG_ID):
            pkt, p = recv_from(sock, ip, timeout)  # skip further BOOTMEs
        if pkt is None:
            log(f'no answer to write request (try {attempt + 1}/{retries})')
            continue
        op = struct.unpack_from('>H', pkt)[0]
        if op == OP_ERROR:
            code = struct.unpack_from('>H', pkt, 2)[0]
            msg = pkt[4:].split(b'\0')[0].decode(errors='replace')
            raise SystemExit(f'device TFTP error {code}: {msg}')
        if op == OP_OACK:
            opts = pkt[2:].split(b'\0')
            o = dict(zip(opts[0::2], opts[1::2]))
            blksize = int(o.get(b'blksize', blksize))
            log(f'device accepted options, blksize {blksize}')
            peer = p
            break
        if op == OP_ACK and struct.unpack_from('>H', pkt, 2)[0] == 0:
            if blksize != 512:
                log('device ignored blksize option; using 512')
            blksize = 512
            peer = p
            break
        log(f'unexpected reply opcode {op}; retrying')
    if peer is None:
        raise SystemExit('device did not accept the TFTP write request')

    total = len(data)
    nblocks = total // blksize + 1          # final block is short (possibly empty)
    t0 = time.time()
    last_report = 0
    for n in range(1, nblocks + 1):
        chunk = data[(n - 1) * blksize:n * blksize]
        blk = n & 0xFFFF
        pkt_out = struct.pack('>HH', OP_DATA, blk) + chunk
        for attempt in range(retries):
            sock.sendto(pkt_out, (ip, peer))
            deadline = time.time() + timeout
            acked = False
            while time.time() < deadline:
                pkt, p = recv_from(sock, ip, deadline - time.time())
                if pkt is None:
                    break
                if len(pkt) < 4 or pkt[:4] == EDBG_ID:
                    continue
                op, b = struct.unpack_from('>HH', pkt)
                if op == OP_ERROR:
                    msg = pkt[4:].split(b'\0')[0].decode(errors='replace')
                    raise SystemExit(f'device aborted transfer at block {n}: error {b} {msg}')
                if op == OP_ACK and b == blk:
                    acked = True
                    break
                # duplicate ACK for the previous block: keep waiting
            if acked:
                break
            log(f'timeout at block {n} (try {attempt + 1}/{retries}), resending')
        else:
            raise SystemExit(f'transfer failed at block {n} ({(n - 1) * blksize} bytes sent)')
        now = time.time()
        if now - last_report >= 2 or n == nblocks:
            last_report = now
            done = min(n * blksize, total)
            rate = done / max(now - t0, 1e-6) / 1e6
            log(f'{done:>11,} / {total:,} bytes  {100 * done / total:5.1f}%  {rate:.2f} MB/s')
    log(f'transfer complete in {time.time() - t0:.0f} s')


def send_jumpimg(sock, ip, port, timeout, total_wait):
    seq = 1
    end = time.time() + total_wait
    log('sending JUMPIMG (launch request)...')
    while time.time() < end:
        hdr = EDBG_ID + bytes([SVC_ADMIN, 0, seq & 0xFF, CMD_JUMPIMG])
        sock.sendto(hdr + bytes(32), (ip, port))  # EDBG_OS_CONFIG_DATA all zero: no KITL
        pkt, p = recv_from(sock, ip, timeout)
        while pkt is not None:
            if pkt[:4] == EDBG_ID and len(pkt) >= 8 and pkt[4] == SVC_ADMIN and pkt[7] == CMD_JUMPIMG:
                log('device acknowledged JUMPIMG; the image should now be launching')
                return True
            pkt, p = recv_from(sock, ip, 0.2)
        seq += 1
    log('no JUMPIMG acknowledgement; check the serial console (the image may already be running)')
    return False


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('image', help='B000FF .bin image (the uncompressed nk.bin)')
    ap.add_argument('--ip', help='device IP (skip waiting for BOOTME)')
    ap.add_argument('--bind', default='0.0.0.0', help='local IP to listen on (default all)')
    ap.add_argument('--port', type=int, default=980, help='local UDP port (default 980)')
    ap.add_argument('--dev-port', type=int, default=980, help='device UDP port (default 980)')
    ap.add_argument('--blksize', type=int, default=1024, help='TFTP block size 512..1024 (default 1024)')
    ap.add_argument('--timeout', type=float, default=1.0, help='per-packet timeout, s')
    ap.add_argument('--retries', type=int, default=10)
    ap.add_argument('--bootme-wait', type=float, default=600, help='seconds to wait for BOOTME')
    ap.add_argument('--no-jump', action='store_true', help='do not send JUMPIMG after the transfer')
    a = ap.parse_args()
    if not 512 <= a.blksize <= 1024:
        ap.error('blksize must be 512..1024 (the boot loader rejects larger values)')

    data = open(a.image, 'rb').read()
    if data[:7] != b'B000FF\n':
        raise SystemExit(f'{a.image} is not a B000FF image (use the uncompressed nk.bin, not nk.bin.comp)')
    start, length = struct.unpack_from('<II', data, 7)
    log(f'{a.image}: {len(data):,} bytes, image 0x{start:08x}..0x{start + length:08x}')

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    sock.bind((a.bind, a.port))
    ip = a.ip or wait_bootme(sock, a.bootme_wait)
    tftp_put(sock, ip, a.dev_port, data, a.blksize, a.retries, a.timeout)
    if not a.no_jump:
        send_jumpimg(sock, ip, a.dev_port, 1.0, 60)


if __name__ == '__main__':
    main()
