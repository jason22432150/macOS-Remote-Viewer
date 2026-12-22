#!/usr/bin/env python3
"""Make an offline, three-file QXL ISO on macOS; never fetch, mount or install anything."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile

ZIP_SHA = "78c079c53b84cc0550841a1a8f71b6bb1fbd4caa48682cd9db132524fd9332d9"
FILES = {
    "qxldod.inf": "ce760456db38bc2f4169cd347ee9bd18129440da6d87274e7e3cae4814b07ab3",
    "qxldod.cat": "2d8411beb9c58ea117c34c59cecd2c0f8df0780b13120cbf6e07b966c415ba13",
    "qxldod.sys": "1b2f517044d5349c6e338c8a035274d1a423c129f376208a8702568812bcff8e",
}


def build(archive, destination):
    if destination.suffix.lower() != ".iso" or os.path.lexists(destination):
        raise ValueError("Choose a new .iso path; existing files are never replaced.")
    with archive.open("rb") as source:
        package = source.read(1_000_001)
    if len(package) > 1_000_000 or hashlib.sha256(package).hexdigest() != ZIP_SHA:
        raise ValueError("Not the pinned official SPICE QXL 0.21 no-MSIs ZIP.")
    import io
    with tempfile.TemporaryDirectory(dir=destination.parent) as work:
        base = Path(work)
        media = base / "image" / "w10" / "amd64"
        media.mkdir(parents=True)
        with zipfile.ZipFile(io.BytesIO(package)) as z:
            for name, digest in FILES.items():
                payload = z.read("w10/amd64/" + name)
                if hashlib.sha256(payload).hexdigest() != digest:
                    raise ValueError("Unexpected driver file: " + name)
                (media / name).write_bytes(payload)
        staged = base / "verified.iso"
        subprocess.run(["/usr/bin/hdiutil", "makehybrid", "-iso", "-joliet", "-default-volume-name",
                        "QXL_021", "-o", str(staged), str(base / "image")], check=True)
        os.link(staged, destination)  # atomically fail if the destination began to exist
    print(f"Created {destination}. No VM was contacted and no media was mounted.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("official_zip", type=Path)
    parser.add_argument("new_iso", type=Path)
    args = parser.parse_args()
    try:
        build(args.official_zip, args.new_iso)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        parser.exit(1, f"{error}\n")
