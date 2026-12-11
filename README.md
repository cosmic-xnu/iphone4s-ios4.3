# iphone4s-ios4.3

An IPSW builder to bring iOS 4.x to the iPhone 4S
(`iPhone4,1`/`n94ap`), built from the iPad2,1 (Wi-Fi) IPSW — Apple
shipped that IPSW containing an `n94` kernelcache, a genuine 4S kernel.

---

## TODO

* [ ]	Fix invalid iBSS.
* [ ]	Fix iBEC.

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
iphone4s-ios4.3 port43   # creates firmware/modified/iPhone4,1_4.3_8F191_8GB_Restore.ipsw
```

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
iphone4s-ios4.3 verify <ipsw>     # verify a built port IPSW
```

## Using it in Legacy iOS Kit

1. Use the created file as the **DRA v6 Target IPSW**, stock 6.1.3 as
   Base: `./restore.sh` → Restore/Downgrade → DRA v6. This takes the
   iOS 4 powdersn0w path (`ipsw_prepare_ios4powder`).
2. Accept the SHA1-mismatch warning (modified IPSW).
3. Required local Legacy iOS Kit changes (already applied in the local
   copy this was developed on; backup `restore.sh.bak-before-43port`):
   - **Seeded keys cache** `saved/firmware/iPhone4,1/8F191/index.html`:
     no official iPhone4,1/8F191 keys page exists. It merges the
     iPad2,1 8F191 keys (rootfs/ramdisks) with the 10B329 n94 keys
     (iBoot/iBSS/… donor files), the 9A334 DeviceTree key, and a
     filename-only `Kernelcache` entry (see limitations).
   - **Two gated skips** in `restore.sh` (only for `iPhone4,1` +
     `8F191`, everything else unchanged):
     - `ipsw_prepare_bundle`: don't decrypt/re-encrypt the restore
       kernelcache (its key is unpublished — powdersn0w would garble
       it; the encrypted Apple kernelcache is kept for both
       `KernelCache` and `RestoreKernelCache`).
     - `ipsw_prepare_ios4powder`: skip Legacy iOS Kit's own
       `patch_iboot` (`--433` expects a 4.3-era iBoot, which never
       shipped for n94); powdersn0w patches the donor 6.1.3 iBoot into
       `iBoot2` itself.
   - **SHA1-record patch** in `ipsw_verify()` mismatch branches
     (`device_base_sha1="$IPSWSHA1L"`, `device_target_sha1="$IPSWSHA1L"`),
     so powdersn0w accepts the modified target IPSW.
4. Creation of the custom IPSW through this path is **verified
   offline** (byte-identical installed kernelcache, `iBoot2` produced
   by powdersn0w, rootfs grown to 2000 MiB). A prebuilt custom IPSW
   from that verified run may be in `firmware/modified/`
   (`iPhone4,1_4.3_8F191_CustomP6-<ECID>.ipsw`, built without jailbreak
   tars); if you rebuild the target, delete Legacy iOS Kit's cached
   `*_Custom*.ipsw` first or it will restore the stale file.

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
