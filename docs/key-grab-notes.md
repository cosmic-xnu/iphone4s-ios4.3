# n94 4.3 kernel key-grab notes

Goal: recover the plaintext of `kernelcache.release.n94` (iOS 4.3, 8F191),
whose KBAG key was never published.  The KBAG is AES-wrapped with the SoC
GID key, so it can only be unwrapped on a device.

## Route: hook iBEC (6.1.3 iBEC is patchable; its key is public)

iBEC is a raw ARM image (exception vectors at 0, no Mach-O), loaded at
`0x9ff00000`.  File offset = VA - 0x9ff00000.

Useful strings (file offsets): `bootx` 0x33ba2, `kernelcache` 0x33b72,
`image3_load` 0x3a4dd, `image3_load_decrypt_payload` 0x3a566,
`aes_hw_crypto_cmd` 0x34532, `aes_crypto_cmd` 0x3bd54.

Functions found:
* `aes_hw_crypto_cmd` ~ 0x9ff024a4 (assert string xref at 0x9ff027a8)
* `aes_crypto_cmd`    = 0x9ff22090 (assert string xref at 0x9ff220de)
* `image3_load` code  ~ 0x9ff1aa0c

`aes_crypto_cmd` call sites inside `image3_load_decrypt_payload`:
* 0x9ff1af04  op 0x11, decrypts the 16-byte keybag into sp+0x5c
* 0x9ff1af26  op 0x11, decrypts the kernel payload:
               r1 = src (sp+0x1c), r2 = len (sp+0x28); returns at 0x9ff1af2a
* 0x9ff1b0b8  op 0x10 (GID), r1 = KBAG data, r2 = out (sp+0xc), r3 = 0x10,
               stack {0x100, 0, 0}  -> first half (key)
* 0x9ff1b0d0  op 0x11, r1/r2 = r5, r3 = r8, stack {0, fp}
               -> second half (IV / payload key setup)

## Hook plan
1. Stub in a zero region of iBEC that runs the original call(s), then
   hexdumps the 16-byte key at sp+0xc (and IV) or the decrypted payload.
2. Print via iBEC's printf/debug routine (e.g. 0x9ff32640, called with a
   format string) -- the USB iBoot console does return output
   (verified with `getenv` over irecovery -s).
3. Re-encrypt the patched iBEC as Img3 (10B329 iBEC key/IV are public).
4. Enter kDFU, send the patched iBEC, then the n94 4.3 kernel, and read
   the console.

If the plaintext kernel is dumped, the key is not even needed: iBoot
accepts a KBAG-less plaintext Img3, so the patched kernel can be
re-inserted directly.

## Attempt log
- Stub built and verified by disassembly (Thumb-2): hook at 0x9ff1b0bc
  (`bl 0x9ff42826`), stub dumps 32 bytes from sp+0x2c as `%02x` via the
  printf-style routine at 0x9ff32640, then restores registers and
  returns to 0x9ff1b0c0.
- Patched iBEC re-encrypted with the 10B329 iBEC key and sent from kDFU.
- Result: the device disconnected (iBEC executed) but no console dump
  was captured; next step is to reconnect and iterate (cave
  executability, printf ABI, fewer bytes per call).

## image3 client reference
`restored_external` (6.1.3 restore ramdisk, extracted from 048-2516-005.dmg)
uses `AppleImage3NORAccess`: strings show `update_iBoot_image3_NOR_access`,
`write_image3_data`, `ramrod_ticket_create_img3`.
- Mach-O: __TEXT vmaddr 0x1000, fileoff 0, size 0x8f000
- "AppleImage3NORAccess" string: file 0x8f218, VA 0x90218
- its only pointer reference is a data word at 0xdc0f8 (__DATA), i.e. the
  client code loads it through a table -- next step is to trace the
  table's user and the IOConnectCallMethod selectors.
No AES library exists on the 6.1.3 rootfs, so the ioctl ABI cannot be
lifted from a userspace dylib; it must be reversed from restored_external
(or the kernel's AppleImage3NORAccess kext) and reimplemented in a static
ARM Mach-O tool.
- The "AppleImage3NORAccess" string at VA 0x90218 is part of a
  __cfstring object at 0xdc0f0 {isa=0, flags=0x7c8, cstring=0x90218,
  length=0x14}.  Nothing in the binary references 0xdc0f0 (or 0xdc0f8)
  by literal, so the object is either reached through a runtime-built
  table or is only used for diagnostics.  The real service name/selector
  path needs dynamic tracing (e.g. lldb on an ARM device) or a deeper
  IOKit call-graph analysis.
