# Technical notes

These were worked out by decompiling `pboot_rel.bin` and the scope's `PalSysManagement.dll` from firmware 7.66, and by tests on one DSOX4154A. Function names like `FUN_80008e8c` are Ghidra's automatic names, at pboot's run address.

## Hardware

| Item | Value |
|---|---|
| Board | Agilent P500 (board rev 4, chip "BD") |
| CPU | ST SPEAr600 (ARM926EJ-S) |
| DRAM | 128 MiB at phys 0x00000000 (Windows CE VA 0x80000000) |
| NOR flash | 512 KiB: U-Boot, pboot at 0xF8050000, U-Boot environment |
| NAND | 256 MiB, `fsmc-ecc1` (1-bit hardware ECC); appears as 0xD0000000 in pboot and CE |
| OS | Windows CE 6.0, ARMV4I |

## Boot chain

```
U-Boot 2010.03 (Agilent P500)
  preboot = fpga; expi 62500
  bootcmd = run keyrst; run bootCeFlash      bootCeFlash = bootm 0xf8050000
    -> pboot  (gzip uImage, load/entry 0, WinCE 6.0 Ethernet boot loader, built Oct 29 2015)
         reads its settings from the U-Boot environment
         loads image 1..nimages from NAND (decompressing XPRS) and jumps to it
```

pboot's settings, from the U-Boot environment:

| Variable | Meaning |
|---|---|
| `image1`, `image2`, `image3` | Image addresses: `0xD0000000–0xD7FFFFFF` (NAND) or `0x80000000–0x87FFFFFF` (RAM, VA; = U-Boot phys `0x0xxxxxxx`) |
| `nimages` | Number of images to try |
| `fimage` | Image to load first |
| `pbootdelay` | Menu delay in seconds |
| `dhcp`, `ipaddr`, `netmask`, `ethaddr` | Network |
| `uart2` | Debug baud rate |

Layout of the tested unit:

```
splashdata = 0xd0000000
fpgadata   = 0xd0060000   fpgasize = 0xB62E4
image1     = 0xd0400000   (main image, XPRS-compressed as in nk.bin.comp; ~0x400000..0x2A50000)
fsstart    = 0x4400000    numfilesystems = 2
lengthfilesystem1 = 0x4000000    lengthfilesystem2 = 0x7C00000
```

## Image formats

- **`.comp` (XPRS):** `'XPRS'`, u32 total size, then chunks: u32 header (bit 31 = stored, bit 30 = an explicit u32 output size follows, bits 0–29 = compressed size) and MS-XCA plain LZ77 data. Each chunk expands to 64 KiB, the last to the remainder. Images are stored in NAND exactly like this, and pboot decompresses them while loading (`CeDecompressFlash`).
- **`nk.bin` (B000FF):** `"B000FF\n"`, u32 image start, u32 image length, then records of (u32 address, u32 length, u32 checksum, data). A final record with address 0 gives the entry point. For 7.66: start 0x80361000, length 0x5444B60, 224 records, entry 0x80362000.
- **RAM images are copied as-is, without decompression.** A `.comp` placed in RAM gives `BL_IMAGE_TYPE_UNKNOWN`. The image type check is `FUN_80008e8c`, the RAM/flash read split is `FUN_80008a04`, and the compression check is `FUN_800083c0`.

## pboot download protocol (menu `d`)

This is the protocol that `tools/ceboot.py` implements.

1. **BOOTME:** the device broadcasts UDP to port 980. EDBG admin header: `'EDBG'` (u32 0x47424445), service 0xFF, flags, seq, cmd 0 (BOOTME). The payload carries version, MAC, IP, platform id ("SH600"…) and device name. Sent by `FUN_8000e2c8`.
2. **TFTP:** the device's TFTP server listens on UDP 980 and replies from port 980 (`FUN_8000c0d4`, `FUN_8000bdf8`).
   - Only a WRQ for `boot.bin` in mode `octet` is accepted.
   - The only option is `blksize`, accepted for values 512–1024. With the option, the device answers OACK; without it, ACK 0.
   - Block numbers are 16-bit and wrap; the 88 MB image needs about 85,800 blocks at 1024 bytes. The transfer ends with a short (possibly empty) block.
   - Records are checked as they arrive (address range, checksum). Records at flash addresses are written to flash (`FUN_80008fcc` / `FUN_800110f8`). The records in `nk.bin` are all in RAM, so **a download never writes to flash.**
3. **JUMPIMG:** EDBG admin cmd 2, payload `EDBG_OS_CONFIG_DATA` (32 bytes; all zero means no KITL). It is accepted only from the host that did the TFTP download. The device echoes the 8-byte header with flags = 5, then launches the image (`FUN_8000e104`, `FUN_80007100`).

## Firmware updater

`install.xml` runs:

```
\windows\loadP500Flash -u ceImage1 %TEMP%\nk.bin.comp            (on failure: reboot)
\windows\loadP500Flash -u ceImage2 recover.nk.bin.comp           (on failure: continue)
```

`loadP500Flash` (internally `loadInfiniiVisionFlash` 1.90) calls `FWUpdate` in `PalSysManagement.dll`. It reads `image%d`, `fsstart` and `splashdata` from the U-Boot environment through the `UBO1:` driver. The address check (`FUN_40d013e0`):

```c
if ((addr & 0xF0000000) == 0xD0000000 &&
    (off = addr & 0x0FFFFFFF) >= 0x400000 &&
    off < fsstart /* 0x2C00000 if fsstart is not set */) {
    *offset = off; return 0;
}
return -10;
```

So an image slot pointing at RAM, at offset 0, or into the filesystems is refused, and the updater can't overwrite the filesystems through a bad `imageN` value. `loadP500Flash` has no read or dump function.

## Backing up the NAND

- **pboot** has no upload capability.
- **U-Boot 2010.03** has no `tftpput` and no FAT write. The only way out is a hex dump over the serial console:

  ```
  nand bad
  nand read 0x1000000 0x0 0x400000
  crc32 0x1000000 0x400000
  md.b 0x1000000 0x400000
  ```

  `nand read` skips bad blocks, so offsets in the dump move past each one. The text output is 4–5 times the data size: about 2.5 KB/s at 115200 baud. That is about 25 minutes for 4 MB, 7 hours up to `fsstart`, and 26 hours for the whole chip. A higher `baudrate` (not saved) may work.
- **The running OS** contains `ftpd.dll` and `telnetd.dll`:
  - FTP: user list `infiniivision`, BaseDir `\Windows`, virtual roots `/webdata` → `\temp\webdata` and `/webupdate` → `\Agilent Flash\webupdate`.
  - Telnet: TCP 23, user `infiniivision`.

  Whether these services are enabled by default wasn't determined. If they are, they give a fast file-level copy.
- **A small CE program** that reads raw NAND and sends it over the network would give a fast raw image, but needs an ARM Windows CE toolchain.

## Things that did not work

- `tftpboot` of `nk.bin.comp` into RAM with `image2` pointing at it: `BL_IMAGE_TYPE_UNKNOWN`, because RAM images aren't decompressed.
- `tftpboot` of the 88 MB uncompressed `nk.bin`: U-Boot stalled at random points 7–12 MB in, whatever the load address and whether it used DHCP or a fixed IP.
- Loading in 4 MB parts with several `tftpboot` calls: DRAM contents don't survive a power cycle, and the per-part CRCs didn't match.
- USB boot: neither U-Boot nor pboot can boot from USB. The recovery image can update from USB, but only if `image2` was configured beforehand.
