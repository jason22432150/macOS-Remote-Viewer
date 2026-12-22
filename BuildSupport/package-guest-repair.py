#!/usr/bin/env python3
"""Build source-only, reproducible guest repair kits; no Windows vendor drivers included."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
HELPER = "ed5bc58b78c9a30769c9d35a192a85d2b32e10d9a0ca3c2339804af8db9ebc0e"
INSTALLER = "bae64f27b784c0e9296a9e2826864312264cd0797f3a9823670d5fea6a47ca3b"

def digest(data):
    return hashlib.sha256(data).hexdigest()

def source_commit():
    probe = subprocess.run(["git","rev-parse","--show-toplevel","HEAD"],cwd=ROOT,capture_output=True,text=True,timeout=10)
    lines = probe.stdout.splitlines()
    if probe.returncode or len(lines) != 2 or Path(lines[0]).resolve() != ROOT:
        return "working-tree"
    fixed = ["LICENSE","BuildSupport/package-guest-repair.py","BuildSupport/windows-display-repair-local.swift",
             "GuestTools/qxl_preferred.py","GuestTools/install_qxl_preferred.py","docs/display-repair.md",
             "docs/windows-qxl-driver.md","MacRemoteViewer/Core/Connection/QXLInstall.swift"]
    dirty = subprocess.check_output(["git","status","--porcelain","--",*fixed],cwd=ROOT,text=True,timeout=10).strip()
    return lines[1] if not dirty else "working-tree"

def emit_windows():
    with tempfile.TemporaryDirectory(prefix="mrv-ps-export-") as directory:
        path = Path(directory)/"export"
        subprocess.run(["swiftc",str(ROOT/"MacRemoteViewer/Core/Connection/QXLInstall.swift"),
                        str(ROOT/"BuildSupport/windows-display-repair-local.swift"),"-o",str(path)],timeout=60,check=True)
        return subprocess.check_output([path],timeout=10)

def write_zip(out,name,platform,revision,files):
    manifest = dict(schemaVersion=1,sourceCommit=revision,platform=platform,
                    files={path:digest(data) for path,data in files.items()})
    entries = {**files,"manifest.json":(json.dumps(manifest,sort_keys=True,indent=2)+"\n").encode()}
    path = out/f"MacRemoteViewer-GuestRepair-{name}.zip"
    with ZipFile(path,"w",compression=ZIP_STORED) as handle:
        for label,data in sorted(entries.items()):
            info = ZipInfo(label,date_time=(1980,1,1,0,0,0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            handle.writestr(info,data)
    path.with_suffix(".zip.sha256").write_text(f"{digest(path.read_bytes())}  {path.name}\n")
    return path

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--source-commit")
    parser.add_argument("--linux-only",action="store_true")
    args = parser.parse_args()
    revision = source_commit() if args.source_commit is None else args.source_commit
    if not (revision == "working-tree" or re.fullmatch(r"[a-f0-9]{40}",revision)):
        parser.error("invalid source commit")
    helper = (ROOT/"GuestTools/qxl_preferred.py").read_bytes()
    installer = (ROOT/"GuestTools/install_qxl_preferred.py").read_bytes()
    if digest(helper) != HELPER or digest(installer) != INSTALLER:
        raise ValueError("Guest tools differ from the pinned payload")
    assets = {"README.md":(ROOT/"docs/display-repair.md").read_bytes(),"LICENSE":(ROOT/"LICENSE").read_bytes()}
    args.output.mkdir(parents=True,exist_ok=True)
    print(write_zip(args.output,"Kali-X11","kali-x11-qxl",revision,{**assets,
                   "qxl_preferred.py":helper,"install_qxl_preferred.py":installer}))
    if not args.linux_only:
        print(write_zip(args.output,"Windows-x64","windows-x64",revision,{**assets,
                       "Repair-Display.ps1":emit_windows(),
                       "Official-Windows-Media.md":(ROOT/"docs/windows-qxl-driver.md").read_bytes()}))

if __name__ == "__main__":
    main()
