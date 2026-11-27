# InfiniiVision 4000 X-series: recovering from a corrupted firmware image in NAND

These are tools and a step-by-step guide for bringing back a Keysight (Agilent) InfiniiVision 4000 X-series oscilloscope that stops at boot because its main firmware image in NAND flash has an uncorrectable ECC error.

The method doesn't open the case or touch the boot loaders. The scope's full operating system is sent over Ethernet into RAM and started from there. Once it's running, the normal USB firmware update rewrites the damaged image in flash.

> **Disclaimer.** This project is not affiliated with or endorsed by Keysight Technologies. Use it at your own risk. Firmware files are **not** included: download them from Keysight.

Tested on a DSOX4154A (Agilent P500 board, SPEAr600, 128 MiB DRAM, 256 MiB NAND) with firmware 7.66 (`4000X.7.66.2025110538.ksx`). Other models using the same P500 platform may work, but haven't been tried.

## Symptom

On the scope's serial debug console during boot:

```
Loading image 1 from memory at 0xD0400000
...
Rewrite recommended, internal ECC corrected data at 0x852
...
Incorrect Data 1 EccResult: ...
 EBOOT_ReadFlash failed location d0692000
DeCompressFlash: CeCompressDecode() failed
****** Data record 53 corrupted, ABORT!!! ******
 All images failed

Press r to reset
```

If the unit has no recovery image configured (`image2=0` in the U-Boot environment), it stops here.

## Overview

1. Unpack the firmware update file (`.ksx`) and decompress the main OS image to `nk.bin`.
2. Interrupt U-Boot, start the Windows CE boot loader (pboot), and choose **d) Download**.
3. Send `nk.bin` from a PC with `tools/ceboot.py`. The scope boots its full OS from RAM.
4. Optionally back up your data, then run the normal USB firmware update to rewrite flash.
5. Check that the scope boots from flash again.

Nothing is written to flash until you start the firmware update in step 4.

## What you need

- A serial console connection to the scope's debug UART, 115200 8N1 (minicom, PuTTY, Tera Term…).
- A PC with Python 3 (standard library only) on the same Ethernet subnet as the scope. A direct cable or a small switch works best.
- On the PC, a firewall rule allowing **inbound UDP port 980**.
- The firmware update file, for example `4000X.7.66.2025110538.ksx`, from Keysight's support site. Use the same version for the RAM boot and for the update.
- A FAT32 USB stick.

## Step 1: Get `nk.bin` out of the firmware update file

The `.ksx` is a Microsoft Cabinet (CAB) archive, starting with `MSCF`. It is not a zip file.

Windows:

```powershell
mkdir C:\fw\ksx
expand.exe C:\path\to\4000X.7.66.2025110538.ksx -F:* C:\fw\ksx
```

Linux (should work, not tested):

```sh
cabextract -d ksx 4000X.7.66.2025110538.ksx    # or: 7z x -oksx 4000X.7.66.2025110538.ksx
```

The archive contains 11 files:

| File | Contents |
|---|---|
| `nk.bin.comp` | Main OS image, compressed. **This is the one you need.** |
| `recover.nk.bin.comp` | Recovery OS image, compressed |
| `infiniiVisionSetup.CAB` | Scope application files |
| `install.xml` | Update script |
| `pboot_rel.bin` | pboot boot loader (gzip U-Boot image) |
| `UpdateBootLoaders2.exe`, `auxInstallStep.exe` | Update helpers |
| `FPGA4000A.bin` | FPGA bitstream |
| `updateSplashImage.bin`, `splashImage.png` | Boot splash |
| `LGPL.COPYRIGHT.TXT` | Licence text |

`nk.bin.comp` is in Windows CE "XPRS" format: 64 KiB chunks of Microsoft Xpress (LZ77) data. The boot loader can't start a compressed image from RAM, so decompress it first:

```powershell
python tools\unxprs.py C:\fw\ksx\nk.bin.comp C:\fw\nk.bin
```

It takes a few seconds, and the output file must not already exist. For 7.66 the output is:

```
chunks=1341 total=87858455 consumed=40119566 of 40119566
{'image_start': '0x80361000', 'image_length': '0x5444b60', 'records': 224, 'bad_checksums': 0, 'entry_point': '0x80362000', 'trailing_bytes': 0}
```

For any version, check that `bad_checksums` is 0, `trailing_bytes` is 0 and that the file starts with `B000FF`. The SHA-256 of the 7.66 `nk.bin` is `451ffaaaf35cff1ec010a1d66808b2ded2fb5199b4b71275bcea614f9749691b`.

## Step 2: Start the boot loader's download mode

1. Connect the serial console and power on the scope.
2. When `Press space to stop autoboot` appears, press **Space**. You get the `p500>` prompt.
3. Save the environment for reference: run `printenv` and keep the output.
4. Type `boot`. pboot starts, fails on image 1 as before, and shows its menu:

   ```
   l) Load memory resident image Load image 1 now
   1) Load memory resident image 1 now
   2) Load memory resident image 2 now
   3) Load memory resident image 3 now
   d) Download from platform builder now
   u) Start u-boot by resetting
   v) Verify Images
   >
   ```

   If you get `Press r to reset` instead of the menu, press a key during the boot delay. Check that the IP address shown under *P500 Boot Loader Configuration* is on your PC's subnet. pboot uses DHCP if it is enabled, and the saved address otherwise.
5. Press **d**. pboot now sends BOOTME broadcasts on UDP port 980 and waits for an image.

## Step 3: Send the image

On the PC, from this repository's folder:

```powershell
python tools\ceboot.py C:\fw\nk.bin
```

Expected output:

```
BOOTME from <scope ip>:980 {...}
device accepted options, blksize 1024
    ...progress lines...
transfer complete in NN s
device acknowledged JUMPIMG; the image should now be launching
```

The transfer is about 88 MB and takes a few minutes. The serial console then shows the records loading, and the scope boots to its normal screen.

| Option | Use |
|---|---|
| `--ip A.B.C.D` | Scope address, if its BOOTME broadcasts don't reach the PC |
| `--bind A.B.C.D` | PC address to use, if the PC has several network adapters |
| `--blksize 512` | Smaller packets, if the transfer keeps timing out (512–1024, default 1024) |
| `--timeout`, `--retries` | Per-packet timeout (s) and retry count |
| `--no-jump` | Transfer only, don't start the image |

**Troubleshooting**

- *no BOOTME received*: check the firewall (UDP 980 inbound), the subnet, and that you pressed `d`. Try `--ip`.
- *repeated timeouts*: try `--blksize 512`, use a direct cable or switch, and turn off Wi-Fi on the PC.
- `BL_IMAGE_TYPE_UNKNOWN` on the console: you sent `nk.bin.comp`. Send the decompressed `nk.bin`.
- If anything goes wrong, power-cycle and start again from step 2. Nothing has been written to flash.

The OS is only in RAM, so a power cycle loses it.

**Why not U-Boot's `tftpboot`?** U-Boot's environment even contains a `ramboot` recipe. On the tested unit, though, U-Boot's TFTP stalled at random points (7–12 MB into the 88 MB image), whatever the load address and whether it used DHCP or a fixed IP. pboot's own download protocol was reliable.

## Step 4: Back up, then rewrite flash

**Back up first, if you can.** Calibration, licences and settings live in the NAND filesystems, which start at offset `fsstart` (0x4400000). The firmware update shouldn't touch them. The OS contains FTP and telnet servers (user `infiniivision`) that may or may not be enabled. Try `ftp <scope ip>` / `telnet <scope ip>`, and save setups and licence information to USB from the scope's menus. See [docs/TECHNICAL_NOTES.md](docs/TECHNICAL_NOTES.md#backing-up-the-nand) for a raw dump through U-Boot, which is slow.

**Firmware update:**

1. Copy the original `.ksx` file to the USB stick and insert it.
2. Run the firmware update from the scope's menus (see the user's guide, *Updating software and firmware*).
3. The updater writes the main image to NAND at 0xD0400000. Let the scope reboot when asked.

If you changed `image2` to a RAM address during experiments, the recovery-image step reports error **0x0423**. That is harmless: the updater only accepts flash addresses in `[0xD0400000, 0xD0000000 + fsstart)`, rejects the RAM address, and continues. For any other error, note the code and don't power off until the updater has finished.

## Step 5: Check the boot

1. If you changed U-Boot variables, restore them at `p500>`, for example:

   ```
   setenv nimages 1
   setenv image2 0
   saveenv
   ```

2. Boot and watch the console. A good boot shows `Loading image 1 from memory at 0xD0400000`, then `BL_IMAGE_TYPE_BIN`, with no `Incorrect Data` or `Data record … corrupted`.
3. Check that the scope starts normally and that calibration status and installed options are as before.

If the image goes bad again soon after a fresh update, that area of the NAND is wearing out.

## Optional: configure a recovery image

With a recovery image, a future failure of the main image drops into a recovery screen that asks for a USB stick with a `.ksx` file, so no serial or network work is needed. After a good boot, confirm that the main image ends well below NAND offset 0x3000000, then:

```
setenv image2 0xd3000000
setenv nimages 2
saveenv
```

Run the firmware update once more. This time it also writes `recover.nk.bin.comp` (about 11 MB) to 0xD3000000. `image2` must lie in flash between 0xD0400000 and 0xD0000000 + `fsstart`, and must not overlap image 1.

## Tools

| File | Purpose |
|---|---|
| [`tools/ceboot.py`](tools/ceboot.py) | PC-side pboot download (BOOTME, TFTP `boot.bin`, EDBG JUMPIMG), the equivalent of Platform Builder's download |
| [`tools/unxprs.py`](tools/unxprs.py) | Decompresses XPRS `.comp` images to B000FF `.bin` (uses `xpress_plain.py`) |
| [`tools/dumprom.py`](tools/dumprom.py) | Extracts modules (rebuilt as PE files) and files from a B000FF `nk.bin`: `python tools/dumprom.py nk.bin outdir` (uses `cerom.py`, `cecompress.py`, `lzx.py`) |
| [`tools/test/fakedev.py`](tools/test/fakedev.py) | Simulated pboot device for testing `ceboot.py` locally, with optional packet loss |
| [`tools/ghidra_scripts/`](tools/ghidra_scripts) | Ghidra headless scripts used to decompile pboot and the updater |

All Python tools use the standard library only (tested with Python 3.14).

Test `ceboot.py` without a scope:

```sh
python tools/test/fakedev.py --dev-port 9800 --host-port 9801 --drop 0.01
python tools/ceboot.py nk.bin --port 9801 --dev-port 9800      # in a second terminal
```

The simulator prints the SHA-256 of what it received, which should match the image's hash.

## Technical background

See [docs/TECHNICAL_NOTES.md](docs/TECHNICAL_NOTES.md) for the boot chain, the pboot download protocol, the image formats, the updater's address checks and the NAND layout.

## License

The tools and documentation in this repository are licensed under the [GNU General Public License v3.0](LICENSE).

This licence does not cover Keysight's firmware, which is not included. Keysight, Agilent and InfiniiVision are trademarks of their respective owners.
