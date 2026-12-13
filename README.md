# iphone4s-ios4.3

An IPSW builder to bring iOS 4.x to the iPhone 4S
(`iPhone4,1`/`n94ap`), built from the iPad2,1 (Wi-Fi) IPSW — Apple
shipped that IPSW containing an `n94` kernelcache, a genuine 4S kernel.

---

## Status

The IPSW in this repo is specifically made for **Legacy iOS Kit's
tethered downgrade** flow ("Restore/Downgrade -> Other (Tethered)"),
with the fork below.

* [x]	Invalid iBSS stage: skipped (iBEC is preloaded; idevicerestore
  starts in Recovery).
* [x]	iBEC: accepted and executed.
* [ ]	Kernel hand-off (`Failed to place device in restore mode`).
  Tested variants: donor bootchain, 4.3 bootchain (iBEC/iBoot), 4.3
  DeviceTree, and finally a fully iPad-native restore stage (iBEC, DT,
  ramdisk and RestoreKernelCache all from the iPad2,1 4.3 IPSW).  All
  reach the same wall: the 4.3 kernel (Darwin 11, xnu-1735) never starts on the
  4S hardware, while the stock 6.1.3 kernel does (control test).  This
  looks like a hardware-support gap in the 4.3 kernel (NAND/controller
  init hanging before USB/display come up), not an IPSW metadata issue.
  Also tested: the 6.1.3 restore engine (kernel and both restore
  ramdisks) installing the 4.3 rootfs -- the screen flashes white then
  goes black, but the device never enters restore mode either.
  Latest findings: with iBEC's kernel validation bypassed, the n94 4.3
  kernel does execute (red flashing garbage on screen, display config
  mismatch) but hangs before USB comes up; the iPad k93 4.3 kernel
  behaves the same, so it is not n94-specific; the 6.1.3 kernel with the
  4.3 ramdisk also hangs.  Only fully matched component sets run.
  Final technical conclusion: the 4.3 kernel ships the iPad 2's PMU
  driver (pmu,d1946) but has no driver for the 4S's PMU (pmu,d1881) --
  verified by searching the decrypted k93 kernel: `d1946` present,
  `d1881` absent.  The 4S display stack also differs (mipi-dsim variant,
  panel LDO/reset sequences).  The 4.3 kernel therefore cannot support
  the 4S hardware regardless of DeviceTree or boot-chain changes, and
  the n94 4.3 kernel cannot be patched (unpublished key).
  Last device run: after the iBEC validation bypass, the 4.3 kernel
  prints (garbled due to the panel mismatch) and then panics (red
  screen) during hardware init -- it runs but cannot complete boot.
  Going further needs kernel-level work (or the unpublished n94 4.3
  kernel key).

---

Single-file Python script (`main.py` in the repo root, run it directly
with `./main.py …`, or install it for the `iphone4s-ios4.3` command).
It only creates/verifies IPSW files; Legacy iOS Kit handles everything
device-side. Only dependency: `cryptography`.

## Build the port IPSW

```bash
pipx install .        # or: python3 -m pip install .
# put both stock IPSWs in firmware/original/:
#   iPad2,1_4.3_8F191_Restore.ipsw
#   iPhone4,1_6.1.3_10B329_Restore.ipsw
iphone4s-ios4.3 port43   # creates firmware/modified/iPhone4,1_4.3_8F191_Restore.ipsw
```

Two bootchain variants can be built:

| Variant | Command | SHA256 of output |
|---|---|---|
| donor bootchain (6.1.3 n94 iBSS/iBEC/iBoot) | `port43` | `8343826bb275c1f6e23f3dfa1beb65eb0f53cfd3f45580c37527a51e00ce06c7` |
| 4.3 bootchain (iPad2,1 4.3 iBEC/iBoot/DeviceTree under n94ap names; iBSS stays donor since it is skipped and powdersn0w's patchiBoot only handles iOS 5/6 iBSS) | `port43 --bootchain ipad` | `0c1b95ef117b4138d0feaf19d6a77046861e7dc54fd5a42da0a3f2d6267b5d77` |

The 4.3-bootchain variant exists because the restore died at the kernel
hand-off while a 6.1.3-era iBEC (Darwin 13) was loading the 4.3 kernel
(Darwin 11); LIK's own 4.3 path is written around a 4.3-era iBoot.

When testing the `--bootchain ipad` variant, seed the variant keys
cache instead (its iBEC/iBoot are iPad 4.3 files, so the donor keys
would decrypt them to garbage):

```bash
cp resources/firmware-keys/iPhone4,1_8F191_43boot_index.html \
   ~/Legacy-iOS-Kit-n94-8GB-5/saved/firmware/iPhone4,1/8F191/index.html
```

and run LIK with `N94_BOOTCHAIN43=1` so its iPad2 `--433` iBoot patches
are applied to the 4.3 iBoot.

`port43` grafts, byte-for-byte, from the iPad2,1 4.3 IPSW: the rootfs
(`038-0776-002.dmg`), restore/update ramdisks (`038-0789/0779-002.dmg`)
and `kernelcache.release.n94` — onto the 6.1.3 iPhone4,1 donor's
bootchain (LLB/iBoot/iBEC/iBSS), logos and baseband entry, using the
iOS 5.0 n94 DeviceTree tracked in this repo at
`firmware/extracted/DeviceTree.n94ap.img3` (required; or
`--devicetree-img3`): it shares the 4.3-era DT format generation
(header `0x0f`, vs 6.1.3's `0x11`), so it fits the 4.3 kernel far
better than the donor DT. (The seeded LIK keys cache's DeviceTree
entry must match the DT bytes used; currently the 9A334 key.) No
iOS 5 IPSW is needed in the project — only that one extracted DT file,
which is committed to git.

Everything is relabelled `iPhone4,1` 4.3/8F191 with
`SystemPartitionPadding "8": 80` and `MinimumSystemPartition 1500`
(the 4.3 ramdisk's own `SystemPartitionSize`). Stock manifest digests
(payload hashes) are preserved verbatim for unchanged donor/grafted
files — idevicerestore's ticket personalization looks components up
by them; only the n94 kernelcache, which has no stock digest anywhere,
uses SHA1(file). Output ends in `Restore.ipsw` (Legacy iOS Kit picker
filter), plain deflate/no-ZIP64 like stock.

```bash
iphone4s-ios4.3 info [ipsw]       # summarise an IPSW
iphone4s-ios4.3 port43            # build the port IPSW
```

Useful variant flags:

```
--bootchain ipad      # 4.3-era iBEC/iBoot/DeviceTree (see table below)
--restore-kernel donor # boot the 4.3 restore ramdisk with the 6.1.3 donor kernel
```

```
iphone4s-ios4.3 verify <ipsw>     # verify a built port IPSW
```

## Using it in Legacy iOS Kit

This is the intended use: `./restore.sh` -> Restore/Downgrade ->
**Other (Tethered)** -> select the port IPSW as Target (base is the
latest signed 9.3.6).

1. Use the fork **`cosmic-xnu/Legacy-iOS-Kit-n94-8GB-5`**
   (`git clone https://github.com/cosmic-xnu/Legacy-iOS-Kit-n94-8GB-5`).
   On top of upstream LIK it carries gated `iPhone4,1`+`8F191` changes:
   - accept the SHA1 mismatch of modified IPSWs (records the actual hash
     so powdersn0w accepts the target)
   - don't decrypt/re-encrypt the restore kernelcache (its key is
     unpublished; the encrypted Apple copy is kept for both
     `KernelCache` and `RestoreKernelCache`)
   - skip LIK's own `patch_iboot --433` (it expects a 4.3-era iBoot,
     which never shipped for n94; powdersn0w patches the donor 6.1.3
     iBoot into `iBoot2` itself)
   - preload the patched iBEC via `irecovery` before idevicerestore: the
     kloader pwned iBSS ignores iBSS re-uploads (even stock signed
     ones), but executes iBEC; idevicerestore then starts in Recovery and
     the invalid-iBSS stage is skipped
   - the upstream version/update check is disabled (it would
     `git reset --hard` local patches away)
2. Seed the 8F191 keys cache (no official iPhone4,1/8F191 keys page
   exists), from this repo:
   ```bash
   mkdir -p saved/firmware/iPhone4,1/8F191
   cp <this repo>/resources/firmware-keys/iPhone4,1_8F191_index.html \
      saved/firmware/iPhone4,1/8F191/index.html
   ```
   It merges the iPad2,1 8F191 rootfs/ramdisk keys with the 10B329 n94
   donor keys, the 9A334 DeviceTree key, and a filename-only
   `Kernelcache` entry.
3. Put the phone on a **jailbroken iOS with OpenSSH**, in Normal mode,
   then enter kDFU (device disconnects into pwned DFU by itself):
   ```bash
   ./restore.sh --kdfu
   ```
4. Immediately run `./restore.sh` → Restore/Downgrade → **DRA v6** →
   Target = the port IPSW built above, Base = stock 6.1.3 → Start
   Restore. Accept the SHA1 warning; this takes the iOS 4 powdersn0w
   path (`ipsw_prepare_ios4powder`).
5. Creation of the custom IPSW through this path is **verified
   offline** (byte-identical installed kernelcache, `iBoot2` produced
   by powdersn0w, rootfs grown to 2000 MiB). The restore then proceeds
   from Recovery; booting the 4.3 kernel is the remaining unproven
   stage (see limitations). If you rebuild the target, delete Legacy
   iOS Kit's cached `*_Custom*.ipsw` first or it will restore the stale
   file.

## Known limitations (honest list)

- **Unpublished n94 kernelcache key.** The 8F191
  `kernelcache.release.n94` key/IV was never published (Apple never
  shipped 4.3 for the 4S), so the kernel **cannot be modified** — in
  particular the late-NAND fix that iOS 5 needed cannot be applied
  here. On late 8GB units (single-CE PPN NAND, PTAB major 1 created by
  the 6.1.3-based restore), the stock 4.3 kernel will likely misread
  the partition table and fail to boot. This is the main open risk;
  fixing it needs the kernel key (e.g. dumped from a device via pwned
  iBEC/SSH ramdisk).
- **iPad rootfs/UI.** The filesystem is the iPad2,1 one (no Phone app,
  iPad SpringBoard expectations on a 640×960 phone screen). Expect a
  hobbyist-grade result at best, not a daily driver.
- **DeviceTree version.** Mitigated: the shipped port uses the iOS 5.0
  n94 DT (same DT format generation as 4.3, header `0x0f`) instead of
  the 6.1.3 donor (`0x11`). If the 4.3 kernel still rejects it, a true
  4.3-era n94 DT would be needed (none was ever shipped).
- **Baseband/activation** on the iPad rootfs over the 4S Trek baseband
  is untested; expect the same class of issues as other cross-device
  ports.

Outputs land in `firmware/modified/` with a `.sha256` sidecar and a
`.patch-report.json`. Source IPSWs are never overwritten and are
gitignored (Apple's binaries; also >100 MB/file for GitHub).

MIT, see [LICENSE](LICENSE). Firmware keys are published research data
(The Apple Wiki); firmware binaries are Apple's and are never included.
Not affiliated with Legacy iOS Kit.
