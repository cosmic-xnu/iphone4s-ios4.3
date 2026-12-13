#!/usr/bin/env python3
"""iphone4s-ios4.3: experimental iOS 4.3 port IPSW for the iPhone 4S.

Single-file tool that builds an iPhone4,1 iOS 4.3 (8F191) IPSW from the
iPad2,1 (Wi-Fi) 4.3 IPSW -- which Apple shipped with an ``n94``
kernelcache inside -- grafted onto the 6.1.3 iPhone4,1 donor bootchain,
for use as the DRA v6 target IPSW in Legacy iOS Kit (see README).

Commands: ``port43`` (build the port), ``info``, ``verify``.
This tool only creates/verifies the file; it never touches a device.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import plistlib
import shutil
import sys
import zipfile
from pathlib import Path


class Error(Exception):
    pass


def find_ipsw(argument: str | None) -> Path:
    if argument:
        path = Path(argument)
        if path.is_file():
            return path
        raise Error(f"IPSW not found: {path}")
    import os
    env = os.environ.get("IPHONE4S_IOS43_IPSW")
    if env and Path(env).is_file():
        return Path(env)
    candidates = sorted(Path("firmware/original").glob("*_Restore.ipsw"))
    if candidates:
        return candidates[0]
    candidates = sorted(Path("firmware/modified").glob("*_Restore.ipsw"))
    if candidates:
        return candidates[0]
    raise Error("No IPSW given and none found in firmware/original/ or firmware/modified/")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_plists(zf: zipfile.ZipFile) -> tuple[dict, dict]:
    try:
        return plistlib.loads(zf.read("Restore.plist")), plistlib.loads(zf.read("BuildManifest.plist"))
    except Exception as exc:
        raise Error(f"Cannot parse Restore.plist/BuildManifest.plist: {exc}") from exc


def padding_of(restore: dict, manifest: dict) -> dict:
    return {
        "restore_plist": ((restore.get("SystemPartitionPadding") or {}).get("n94") or {}),
        "build_manifest": [
            (i.get("Info") or {}).get("SystemPartitionPadding") or {}
            for i in manifest.get("BuildIdentities") or []
        ],
        "minimum_system_partition": [
            (i.get("Info") or {}).get("MinimumSystemPartition")
            for i in manifest.get("BuildIdentities") or []
        ],
    }


def ramdisk_entry(zf: zipfile.ZipFile, manifest: dict) -> str:
    for identity in manifest.get("BuildIdentities") or []:
        path = ((identity.get("Manifest") or {}).get("RestoreRamDisk") or {}).get("Info", {}).get("Path")
        if path:
            return path
    raise Error("No RestoreRamDisk component in BuildManifest.plist")


# --------------------------------------------------------------------------- #
# iOS 4.3 port: iPad2,1 8F191 -> iPhone4,1 (experimental)
#
# The iPad2,1 4.3 IPSW ships four kernelcaches (k93/k94/k95/n94); the n94
# one is a genuine iPhone 4S kernel (same CPID/platform), but the IPSW has
# no n94 DeviceTree/iBoot/ramdisk identity and its rootfs is the iPad UI.
# The port grafts the 4.3 rootfs + restore ramdisks + n94 kernelcache onto
# the 6.1.3 iPhone4,1 donor's bootchain (LLB/iBoot/iBEC/iBSS) and baseband
# entries, under iPhone4,1 Restore.plist/BuildIdentities so Legacy iOS
# Kit's DRA v6 iOS 4 powdersn0w path accepts it as the target.  The
# DeviceTree is the iOS 5 n94 one (tracked in firmware/extracted/,
# required): its DT format generation (header 0x0f) matches the
# 4.3-era DTs (0x0f), unlike 6.1.3's (0x11).
# Component bytes are copied verbatim (kernelcache included: its 8F191
# key is unpublished, so it cannot be modified -- see README).
# --------------------------------------------------------------------------- #
PORT43_VERSION = "4.3"
PORT43_BUILD = "8F191"
PORT43_TRAIN = "Durango"
PORT43_MIN_SYSTEM = 1500  # SystemPartitionSize in 038-0789-002.dmg options.plist

# Stock BuildManifest digests are payload hashes, NOT SHA1(zip entry).
# They must be preserved verbatim for unchanged files (idevicerestore's
# ticket personalization looks components up by these digests); iBSS/iBEC
# and the n94 kernelcache deliberately use SHA1(file) so the lookup
# misses and personalization is skipped (see build_port43).  The
# tracked iOS 5.0 DT file (SHA1 DT_9A334_FILE_SHA1) carries this digest
# in the stock 9A334 BuildManifest:
DT_9A334_FILE_SHA1 = "2f87e6d47230d15f838b89440d72efb0935ce0fd"
DT_9A334_DIGEST = "1bed4651ee3d6d27cff13166ce6218dbba2608ef"


def _sha1_zip_entry(zf: zipfile.ZipFile, name: str) -> str:
    digest = hashlib.sha1()
    with zf.open(name) as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def find_port_sources(ipad_arg: str | None, iphone_arg: str | None) -> tuple[Path, Path]:
    originals = Path("firmware/original")

    def pick(argument: str | None, patterns: tuple[str, ...], label: str) -> Path:
        if argument:
            path = Path(argument)
            if path.is_file():
                return path
            raise Error(f"{label} IPSW not found: {path}")
        import os
        env = os.environ.get("IPHONE4S_IOS43_IPSW")
        if env and Path(env).is_file() and any(Path(env).name.startswith(p) for p in patterns):
            return Path(env)
        for pattern in patterns:
            candidates = sorted(originals.glob(pattern))
            if candidates:
                return candidates[0]
        raise Error(f"No {label} IPSW given and none found in firmware/original/ (tried {', '.join(patterns)})")

    ipad = pick(ipad_arg, ("iPad2,1_4.3_8F191_Restore.ipsw", "iPad2,1_4.3_*_Restore.ipsw"), "iPad2,1 4.3")
    iphone = pick(iphone_arg, ("iPhone4,1_6.1.3_10B329_Restore.ipsw", "iPhone4,1_6.1.3_*_Restore.ipsw"), "iPhone4,1 6.1.3 donor")
    return ipad, iphone


def build_port43(ipad_path: Path, donor_path: Path, output: Path,
                 min_system: int = PORT43_MIN_SYSTEM,
                 devicetree_img3: Path | None = None,
                 bootchain: str = "donor",
                 restore_kernel: str = "target",
                 restore_ramdisk: str = "target") -> dict:
    if output.resolve() in (ipad_path.resolve(), donor_path.resolve()):
        raise Error("Refusing to overwrite a source IPSW; choose another --out")
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(ipad_path) as zipad, zipfile.ZipFile(donor_path) as zdonor:
        ipad_restore = plistlib.loads(zipad.read("Restore.plist"))
        donor_restore, donor_manifest = read_plists(zdonor)
        if donor_restore.get("ProductType") != "iPhone4,1" or \
                str(donor_manifest.get("ProductBuildVersion")) != "10B329":
            raise Error("Donor IPSW is not the iPhone4,1 6.1.3 (10B329) IPSW")
        rootfs_name = ipad_restore["SystemRestoreImages"]["User"]
        restore_rd_name = ipad_restore["RestoreRamDisks"]["User"]
        update_rd_name = ipad_restore["RestoreRamDisks"]["Update"]
        kernel_name = ipad_restore["KernelCachesByTarget"]["n94"]["Release"]

        # New manifests: donor-shaped, relabelled 4.3/8F191, components grafted.
        new_restore = copy.deepcopy(donor_restore)
        new_restore.update({
            "ProductType": "iPhone4,1",
            "ProductVersion": PORT43_VERSION,
            "ProductBuildVersion": PORT43_BUILD,
            "KernelCachesByTarget": {"n94": {"Release": kernel_name}},
            "RestoreRamDisks": ({"Update": update_rd_name, "User": restore_rd_name}
                                if restore_ramdisk == "target"
                                else dict(donor_restore.get("RestoreRamDisks") or {})),
            "RamDisksByPlatform": ({"s5l8940x": {"Update": update_rd_name, "User": restore_rd_name}}
                                   if restore_ramdisk == "target"
                                   else dict(donor_restore.get("RamDisksByPlatform") or {})),
            "SystemRestoreImages": {"User": rootfs_name},
            "MinimumSystemPartition": {rootfs_name: min_system},
        })
        new_manifest = copy.deepcopy(donor_manifest)
        new_manifest.update({
            "ProductVersion": PORT43_VERSION,
            "ProductBuildVersion": PORT43_BUILD,
        })
        overrides_ipad = {"OS": rootfs_name, "KernelCache": kernel_name,
                          "RestoreKernelCache": kernel_name}
        # --restore-kernel donor: boot the 4.3 restore ramdisk with the 6.1.3
        # donor kernel (which provably starts on this hardware); the installed
        # OS kernel stays the 4.3 n94 one, renamed to avoid a zip name clash.
        renamed_kernel = kernel_name + ".43"
        donor_kernel_path = None
        if restore_kernel == "donor":
            for ident in donor_manifest.get("BuildIdentities") or []:
                kp = ((ident.get("Manifest") or {}).get("KernelCache") or {}).get("Info", {}).get("Path")
                if kp:
                    donor_kernel_path = kp
                    break
            if not donor_kernel_path:
                raise Error("Donor IPSW has no KernelCache component")

        # With --bootchain ipad the iPad's own DeviceTree is used (the restore
        # ramdisk/kernel are the iPad's), so the tracked n94 DT is ignored.
        dt_override = devicetree_img3.read_bytes() if devicetree_img3 and bootchain != "ipad" else None
        dt_path = ((donor_manifest["BuildIdentities"][0]["Manifest"]
                   .get("DeviceTree") or {}).get("Info") or {}).get("Path")
        # Stock digests for the grafted ramdisks, by filename (iPad manifest).
        ipad_manifest = plistlib.loads(zipad.read("BuildManifest.plist"))
        ipad_rd_digests = {}
        ipad_comp_paths: dict[str, str] = {}
        for ipad_identity in ipad_manifest.get("BuildIdentities") or []:
            ipad_comps = ipad_identity.get("Manifest") or {}
            for comp_name, comp_entry in ipad_comps.items():
                cp = (comp_entry.get("Info") or {}).get("Path")
                if cp:
                    ipad_comp_paths.setdefault(comp_name, cp)
            rd = (ipad_comps.get("RestoreRamDisk") or {})
            rd_path = ((rd.get("Info") or {}).get("Path"))
            if rd_path and rd.get("Digest") is not None:
                ipad_rd_digests[Path(rd_path).name] = rd["Digest"]

        # --bootchain ipad: the restore ramdisk is the iPad's, so boot it with
        # the iPad's own restore kernel; the installed OS kernel stays n94.
        k93_kernel = ipad_comp_paths.get("KernelCache") if bootchain == "ipad" else None
        if k93_kernel:
            overrides_ipad["RestoreKernelCache"] = k93_kernel

        # --bootchain ipad: use the iPad2,1 4.3 iBEC/iBoot (4.3-era boot
        # chain, which LIK's --433 iPad2 flow is built around) under the
        # n94ap filenames the target bundle expects.  iBSS stays the 6.1.3
        # donor's: it is skipped (iBEC preload) and powdersn0w's patchiBoot
        # only understands the iOS 5/6 iBSS format ("invalid image" on the
        # 4.3 one).
        bootchain_ipad = {"iBEC", "iBoot", "DeviceTree", "RestoreDeviceTree"} \
            if bootchain == "ipad" else set()

        def entry_bytes(comp: str, old_path: str, identity: dict) -> tuple[zipfile.ZipFile, str, bool]:
            """(source zip, source path, keep donor filename)."""
            if restore_kernel == "donor" and comp == "RestoreKernelCache":
                return zdonor, old_path, False
            if restore_kernel == "donor" and comp == "KernelCache":
                return zipad, kernel_name, False
            if comp in overrides_ipad:
                return zipad, overrides_ipad[comp], False
            if comp in bootchain_ipad and comp in ipad_comp_paths:
                return zipad, ipad_comp_paths[comp], True
            if comp == "RestoreRamDisk":
                if restore_ramdisk == "donor":
                    return zdonor, old_path, False
                erase = (identity.get("Info") or {}).get("RestoreBehavior") == "Erase"
                name = restore_rd_name if erase else update_rd_name
                return zipad, name, False
            return zdonor, old_path, False

        bootchain_replacements: dict[str, bytes] = {}
        for identity in new_manifest.get("BuildIdentities") or []:
            info = identity.setdefault("Info", {})
            info.update({"BuildNumber": PORT43_BUILD, "BuildTrain": PORT43_TRAIN,
                         "MinimumSystemPartition": min_system})
            for comp, entry in (identity.get("Manifest") or {}).items():
                e_info = entry.setdefault("Info", {})
                old_path = e_info.get("Path")
                if not old_path:
                    continue
                src_zip, src_path, keep_name = entry_bytes(comp, old_path, identity)
                if restore_kernel == "donor" and comp == "KernelCache":
                    e_info["Path"] = renamed_kernel
                elif not keep_name:
                    e_info["Path"] = src_path
                elif comp in bootchain_ipad:
                    bootchain_replacements[old_path] = src_zip.read(src_path)
                if entry.get("Digest") is None:
                    continue  # OS / BasebandFirmware: stock has no digest
                if (comp in ("KernelCache", "RestoreKernelCache", "iBSS", "iBEC")
                        and not (restore_kernel == "donor" and comp == "RestoreKernelCache")) or \
                        (keep_name and comp == "iBoot"):
                    # SHA1(file), deliberately NOT the stock payload hash:
                    # stock digests for dfu components would hit the 6.1.3
                    # ticket (donor files are literal 6.1.3 copies), making
                    # idevicerestore personalize the *patched* iBSS/iBEC with
                    # the stock SHSH/KBAG blob and corrupting it.  Known-good
                    # DRA flows (5.0 target, iPad2 4.3) miss the ticket lookup
                    # by digest and skip personalization -- plaintext pwned
                    # images then load directly.  The n94 kernelcache has no
                    # stock digest anywhere, so it uses SHA1(file) too.
                    entry["Digest"] = bytes.fromhex(_sha1_zip_entry(src_zip, src_path))
                elif comp in ("DeviceTree", "RestoreDeviceTree") and keep_name:
                    ipad_dt = ipad_comp_paths.get("DeviceTree")
                    entry["Digest"] = bytes.fromhex(_sha1_zip_entry(src_zip, src_path)) \
                        if not ipad_dt else bytes.fromhex(_sha1_zip_entry(src_zip, ipad_dt))
                elif comp in ("DeviceTree", "RestoreDeviceTree") and dt_override is not None:
                    file_sha1 = hashlib.sha1(dt_override).hexdigest()
                    entry["Digest"] = bytes.fromhex(
                        DT_9A334_DIGEST if file_sha1 == DT_9A334_FILE_SHA1 else file_sha1)
                elif comp == "RestoreRamDisk":
                    digest = ipad_rd_digests.get(Path(src_path).name)
                    if digest is not None:
                        entry["Digest"] = digest
                # else: donor component unchanged -- keep stock digest verbatim
        dump = lambda d: plistlib.dumps(d, fmt=plistlib.FMT_XML, sort_keys=True)
        replacements = {"Restore.plist": dump(new_restore),
                        "BuildManifest.plist": dump(new_manifest),
                        kernel_name: zipad.read(kernel_name)}
        if dt_override is not None and dt_path:
            replacements[dt_path] = dt_override
        replacements.update(bootchain_replacements)
        grafted = {rootfs_name} if restore_ramdisk == "donor" else {rootfs_name, restore_rd_name, update_rd_name}
        dropped = set()
        for value in (donor_restore.get("SystemRestoreImages") or {}).values():
            dropped.add(value)
        for value in (donor_restore.get("RestoreRamDisks") or {}).values():
            dropped.add(value)
        dropped -= grafted
        if restore_ramdisk == "donor":
            dropped -= set((donor_restore.get("RestoreRamDisks") or {}).values())
        # Donor entry order, minus its own rootfs/ramdisks; grafted 4.3
        # images appended.  Plain deflate, no ZIP64 (xpwn rejects v45).
        donor_order = zdonor.namelist()
        with zipfile.ZipFile(output, "w", allowZip64=True,
                             compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zout:
            written = set()
            for info in zdonor.infolist():
                if info.filename in dropped:
                    continue
                new = zipfile.ZipInfo(info.filename, date_time=info.date_time)
                new.compress_type = info.compress_type
                new.external_attr = info.external_attr
                new.internal_attr = info.internal_attr
                new.create_system = info.create_system
                if info.filename in replacements:
                    with zout.open(new, mode="w") as dst:
                        dst.write(replacements[info.filename])
                elif info.filename.endswith("/"):
                    zout.writestr(new, b"")
                else:
                    with zdonor.open(info) as src, zout.open(new, mode="w") as dst:
                        shutil.copyfileobj(src, dst, length=1024 * 1024)
                written.add(info.filename)
            append_names = [rootfs_name, restore_rd_name, update_rd_name]
            if restore_kernel == "donor":
                append_names.append(renamed_kernel)
            if bootchain == "ipad" and k93_kernel and k93_kernel not in written:
                append_names.append(k93_kernel)
            for name in append_names:
                if name in written:
                    continue
                src_name = kernel_name if (restore_kernel == "donor" and name == renamed_kernel) else name
                src_info = zipad.getinfo(src_name)
                new = zipfile.ZipInfo(name, date_time=src_info.date_time)
                new.compress_type = zipfile.ZIP_DEFLATED
                new.create_system = src_info.create_system
                with zipad.open(src_name) as src, zout.open(new, mode="w") as dst:
                    shutil.copyfileobj(src, dst, length=1024 * 1024)
    result = verify_port43(output, ipad_path, donor_path, devicetree_img3, bootchain)
    report = {
        "kind": "ios4.3-port",
        "ipad_source": str(ipad_path), "ipad_source_sha256": sha256_file(ipad_path),
        "donor_source": str(donor_path), "donor_source_sha256": sha256_file(donor_path),
        "output": str(output), "output_sha256": sha256_file(output),
        "output_size": output.stat().st_size,
        "grafted_from_ipad2_4.3": sorted(grafted | {kernel_name}),
        "bootchain": ("iPad2,1 4.3 iBSS/iBEC/iBoot under n94ap names" if bootchain == "ipad"
                      else "6.1.3 donor n94 bootchain"),
        "donor_components_from_6.1.3": "bootchain (LLB/iBoot/iBEC/iBSS), logos/battery/"
                                       "recoverymode, baseband firmware entry"
                                       + ("" if devicetree_img3 else ", DeviceTree"),
        "devicetree_source": (str(devicetree_img3) if devicetree_img3
                              else "6.1.3 donor (DeviceTree.n94ap.img3)"),
        "known_limitations": [
            "n94 kernelcache is byte-identical to the iPad2,1 IPSW copy; its 8F191 key is "
            "unpublished, so it cannot be patched (incl. the late-NAND fix applied to iOS 5)",
            "rootfs is the iPad (iPad2,1) UI, not the iPhone UI",
        ] + ([] if devicetree_img3 else
             ["restore DeviceTree is the 6.1.3 n94 donor (newer DT format than 4.3-era; "
              "pass --devicetree-img3 with an iOS 5 n94 DeviceTree to match the 4.3 era)"]),
        "verification": result,
    }
    output.with_suffix(output.suffix + ".sha256").write_text(
        f"{report['output_sha256']}  {output.name}\n")
    output.with_suffix(".patch-report.json").write_text(json.dumps(report, indent=2))
    return report


def verify_port43(path: Path, ipad_path: Path | None = None,
                  donor_path: Path | None = None,
                  devicetree_img3: Path | None = None,
                  bootchain: str = "donor") -> dict:
    checks: list[tuple[str, bool, str]] = []

    def check(name: str, ok: bool, detail: str = ""):
        checks.append((name, bool(ok), detail))

    if not path.is_file() or not zipfile.is_zipfile(path):
        return {"ok": False, "checks": [{"check": "is_zip", "ok": False, "detail": str(path)}]}
    with zipfile.ZipFile(path) as zf:
        bad = zf.testzip()
        check("zip_crc", bad is None, bad or "")
        entries = set(zf.namelist())
        try:
            restore, manifest = read_plists(zf)
            check("plists_parse", True)
        except Error as exc:
            check("plists_parse", False, str(exc))
            restore = manifest = {}
        if manifest:
            check("labelled_4.3_8f191_iphone4_1",
                  restore.get("ProductType") == "iPhone4,1"
                  and str(restore.get("ProductVersion")) == PORT43_VERSION
                  and str(restore.get("ProductBuildVersion")) == PORT43_BUILD
                  and str(manifest.get("ProductBuildVersion")) == PORT43_BUILD)
            pads = padding_of(restore, manifest)
            check("padding_8gb_present", pads["restore_plist"].get("8") == 80
                  and bool(pads["build_manifest"])
                  and all(p.get("8") == 80 for p in pads["build_manifest"]),
                  str(pads["restore_plist"]))
            # Expected digests: stock-format (payload-hash) digests preserved
            # verbatim for donor/grafted files; SHA1(file) only for the n94
            # kernelcache and a non-stock DeviceTree override.
            expected: dict[str, bytes] = {}
            if donor_path:
                with zipfile.ZipFile(donor_path) as zdonor:
                    _r, donor_man = read_plists(zdonor)
                    for ident in donor_man.get("BuildIdentities") or []:
                        for e in (ident.get("Manifest") or {}).values():
                            p = (e.get("Info") or {}).get("Path")
                            if p and e.get("Digest") is not None:
                                expected[p] = e["Digest"]
            if ipad_path:
                with zipfile.ZipFile(ipad_path) as zipad:
                    ipad_man = plistlib.loads(zipad.read("BuildManifest.plist"))
                    for ident in ipad_man.get("BuildIdentities") or []:
                        e = ((ident.get("Manifest") or {}).get("RestoreRamDisk") or {})
                        p = (e.get("Info") or {}).get("Path")
                        if p and e.get("Digest") is not None:
                            expected[p] = e["Digest"]
            if devicetree_img3 and bootchain != "ipad":
                dt_bytes = devicetree_img3.read_bytes()
                fh = hashlib.sha1(dt_bytes).hexdigest()
                dt_digest = DT_9A334_DIGEST if fh == DT_9A334_FILE_SHA1 else fh
                for ident in manifest.get("BuildIdentities") or []:
                    for comp in ("DeviceTree", "RestoreDeviceTree"):
                        p = (((ident.get("Manifest") or {}).get(comp) or {}).get("Info") or {}).get("Path")
                        if p:
                            expected[p] = bytes.fromhex(dt_digest)
            if bootchain == "ipad":
                for ident in manifest.get("BuildIdentities") or []:
                    for comp in ("DeviceTree", "RestoreDeviceTree"):
                        pth = (((ident.get("Manifest") or {}).get(comp) or {}).get("Info") or {}).get("Path")
                        if pth and pth in entries:
                            expected[pth] = bytes.fromhex(_sha1_zip_entry(zf, pth))
            kernel_rel = ((restore.get("KernelCachesByTarget") or {}).get("n94") or {}).get("Release")
            if kernel_rel and kernel_rel in entries:
                man_kernel_digest = next(
                    (((e.get("Info") or {}).get("Path") == kernel_rel) and e.get("Digest"))
                    for ident in manifest.get("BuildIdentities") or []
                    for e in [((ident.get("Manifest") or {}).get("RestoreKernelCache") or {})]
                    if ((e.get("Info") or {}).get("Path") == kernel_rel and e.get("Digest") is not None))
                if expected.get(kernel_rel) is None or man_kernel_digest != expected[kernel_rel]:
                    expected[kernel_rel] = bytes.fromhex(_sha1_zip_entry(zf, kernel_rel))
            # iBSS/iBEC (and iBoot in the 4.3-bootchain variant): SHA1(file)
            # by design (personalization must miss the ticket)
            boot_comps = ("iBSS", "iBEC") + (("iBoot",) if bootchain == "ipad" else ())
            for ident in manifest.get("BuildIdentities") or []:
                for comp in boot_comps:
                    p = (((ident.get("Manifest") or {}).get(comp) or {}).get("Info") or {}).get("Path")
                    if p and p in entries:
                        expected[p] = bytes.fromhex(_sha1_zip_entry(zf, p))
            missing, bad_digest = [], []
            for identity in manifest.get("BuildIdentities") or []:
                for comp, entry in (identity.get("Manifest") or {}).items():
                    cpath = (entry.get("Info") or {}).get("Path")
                    if not cpath:
                        continue
                    if cpath not in entries:
                        missing.append(cpath)
                    elif entry.get("Digest") is not None and cpath in expected and \
                            entry["Digest"] != expected[cpath]:
                        bad_digest.append(cpath)
            check("manifest_components_present", not missing, ", ".join(sorted(set(missing))[:5]))
            check("manifest_digests_stock_format", not bad_digest, ", ".join(sorted(set(bad_digest))[:5]))
            kernel_name = ((restore.get("KernelCachesByTarget") or {}).get("n94") or {}).get("Release")
            if ipad_path and kernel_name:
                with zipfile.ZipFile(ipad_path) as zipad:
                    kernel_ok = kernel_name in entries and \
                        _sha1_zip_entry(zf, kernel_name) == _sha1_zip_entry(zipad, kernel_name)
                check("n94_kernelcache_is_ipad_bytes", kernel_ok)
            if devicetree_img3 and bootchain != "ipad":
                want = hashlib.sha1(devicetree_img3.read_bytes()).hexdigest()
                check("devicetree_is_iOS5_bytes", all(
                    _sha1_zip_entry(zf, dt) == want
                    for identity in manifest.get("BuildIdentities") or []
                    for dt in [((identity.get("Manifest") or {}).get("DeviceTree") or {}).get("Info", {}).get("Path")]
                    if dt))
            elif donor_path and bootchain != "ipad":
                same = True
                with zipfile.ZipFile(donor_path) as zdonor:
                    for identity in manifest.get("BuildIdentities") or []:
                        dt = ((identity.get("Manifest") or {}).get("DeviceTree") or {}).get("Info", {}).get("Path")
                        if dt and (_sha1_zip_entry(zf, dt) != _sha1_zip_entry(zdonor, dt)):
                            same = False
                check("devicetree_is_donor_bytes", same)
    return {"ok": all(ok for _n, ok, _d in checks),
            "checks": [{"check": n, "ok": ok, "detail": d} for n, ok, d in checks],
            "sha256": sha256_file(path)}



# --------------------------------------------------------------------------- #
# Commands
# --------------------------------------------------------------------------- #
def cmd_info(args) -> int:
    path = find_ipsw(args.ipsw)
    with zipfile.ZipFile(path) as zf:
        restore, manifest = read_plists(zf)
        pad = padding_of(restore, manifest)
        print(f"IPSW:      {path} ({path.stat().st_size} bytes)")
        print(f"Version:   iOS {manifest.get('ProductVersion')} ({manifest.get('ProductBuildVersion')})")
        print(f"Entries:   {len(zf.namelist())}")
        print(f"MinimumSystemPartition (MiB): {pad['minimum_system_partition']}")
        print(f"SystemPartitionPadding: {pad['restore_plist']}")
        print(f"Ramdisk:   {ramdisk_entry(zf, manifest)}")
    if args.sha256:
        print(f"SHA-256:   {sha256_file(path)}")
    return 0


def cmd_port43(args) -> int:
    ipad_path, donor_path = find_port_sources(args.ipad_ipsw or args.ipsw,
                                              args.iphone_ipsw)
    output = Path(args.out) if args.out else Path("firmware/modified") / (
        f"iPhone4,1_{PORT43_VERSION}_{PORT43_BUILD}_Restore.ipsw")
    dt_arg = args.devicetree_img3
    if not dt_arg and Path("firmware/extracted/DeviceTree.n94ap.img3").is_file():
        dt_arg = "firmware/extracted/DeviceTree.n94ap.img3"
    dt_path = Path(dt_arg) if dt_arg else None
    if dt_path is None:
        raise Error("iOS 5 n94 DeviceTree required: firmware/extracted/DeviceTree.n94ap.img3 "
                    "missing (it is tracked in this repo — restore it, or pass --devicetree-img3)")
    if not dt_path.is_file():
        raise Error(f"DeviceTree Img3 not found: {dt_path}")
    report = build_port43(ipad_path, donor_path, output, args.min_system_partition,
                          devicetree_img3=dt_path, bootchain=args.bootchain,
                          restore_kernel=args.restore_kernel,
                          restore_ramdisk=args.restore_ramdisk)
    print(f"Created: {output}")
    print(f"SHA-256: {report['output_sha256']}")
    print(f"Verify:  {'OK' if report['verification']['ok'] else 'FAILED — see patch report'}")
    print("Legacy iOS Kit: use as DRA v6 Target IPSW (iOS 4 powdersn0w path; see README).")
    return 0 if report["verification"]["ok"] else 1


def cmd_verify(args) -> int:
    path = find_ipsw(args.ipsw)
    with zipfile.ZipFile(path) as zf:
        _restore, manifest = read_plists(zf)
    if str(manifest.get("ProductBuildVersion")) == PORT43_BUILD:
        try:
            ipad_path, donor_path = find_port_sources(None, None)
            dt_auto = Path("firmware/extracted/DeviceTree.n94ap.img3")
            bootchain = "donor"
            with zipfile.ZipFile(path) as zf, zipfile.ZipFile(ipad_path) as zipad:
                ib_path = next((((i.get("Manifest") or {}).get("iBoot") or {}).get("Info") or {}).get("Path")
                               for i in (plistlib.loads(zf.read("BuildManifest.plist")).get("BuildIdentities") or []))
                ib_ipad = ((plistlib.loads(zipad.read("BuildManifest.plist")).get("BuildIdentities") or [{}])[0]
                           .get("Manifest") or {}).get("iBoot") or {}
                ib_ipad_path = (ib_ipad.get("Info") or {}).get("Path")
                if ib_path and ib_ipad_path and \
                        _sha1_zip_entry(zf, ib_path) == _sha1_zip_entry(zipad, ib_ipad_path):
                    bootchain = "ipad"
            result = verify_port43(path, ipad_path, donor_path,
                                   dt_auto if dt_auto.is_file() else None, bootchain)
        except Error:
            result = verify_port43(path)
    else:
        result = {"ok": zipfile.is_zipfile(path) and
                  zipfile.ZipFile(path).testzip() is None,
                  "checks": [{"check": "is_zip", "ok": zipfile.is_zipfile(path), "detail": ""}],
                  "sha256": sha256_file(path)}
    print(f"Verify {path}: {'OK' if result['ok'] else 'FAILED'}")
    for c in result["checks"]:
        print(f"  [{'OK' if c['ok'] else 'FAIL'}] {c['check']} {c['detail']}")
    print(f"SHA-256: {result.get('sha256')}")
    return 0 if result["ok"] else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="iphone4s-ios4.3", description=__doc__.splitlines()[0])
    parser.add_argument("--version", action="version", version="iphone4s-ios4.3 0.3.0")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (("info", "summarise an IPSW"),
                            ("port43", "build experimental iOS 4.3 port IPSW for iPhone4,1"),
                            ("verify", "verify a created port IPSW")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("ipsw", nargs="?", default=None)
        if name == "info":
            p.add_argument("--sha256", action="store_true")
        if name == "port43":
            p.add_argument("--ipad-ipsw", default=None,
                           help="iPad2,1 4.3 IPSW (default: auto-discovered in firmware/original/)")
            p.add_argument("--iphone-ipsw", default=None,
                           help="iPhone4,1 6.1.3 donor IPSW (default: auto-discovered)")
            p.add_argument("--out", default=None)
            p.add_argument("--min-system-partition", type=int, default=PORT43_MIN_SYSTEM)
            p.add_argument("--restore-ramdisk", choices=("target", "donor"), default="target",
                           help="restore ramdisk: target (default; the 4.3 iPad one) or donor "
                                "(the 6.1.3 one, a 6.1.3 restore engine installing the 4.3 rootfs)")
            p.add_argument("--restore-kernel", choices=("target", "donor"), default="target",
                           help="kernel used to boot the restore ramdisk: target (default; the 4.3 "
                                "n94/iPad kernel) or donor (the 6.1.3 kernel, which starts on the 4S)")
            p.add_argument("--bootchain", choices=("donor", "ipad"), default="donor",
                           help="donor (default): 6.1.3 n94 LLB/iBoot/iBEC/iBSS; ipad: use the "
                                "iPad2,1 4.3 iBSS/iBEC/iBoot under n94ap names (4.3-era bootchain "
                                "for LIK's --433 iPad2 flow)")
            p.add_argument("--devicetree-img3", default=None,
                           help="iOS 5.x n94 DeviceTree.n94ap.img3 (default: "
                                "firmware/extracted/DeviceTree.n94ap.img3, tracked in this repo; required)")
    args = parser.parse_args(argv)
    try:
        if args.command == "info":
            return cmd_info(args)
        if args.command == "port43":
            return cmd_port43(args)
        return cmd_verify(args)
    except Error as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
