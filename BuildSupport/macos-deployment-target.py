#!/usr/bin/env python3
"""Choose a deployment target that can run on the selected build host."""
import re
import sys


def version(value):
    if not re.fullmatch(r"[0-9]+\.[0-9]+(?:\.[0-9]+)?", value):
        raise ValueError("invalid macOS version: " + value)
    parts = tuple(map(int, value.split(".")))
    return parts + (0,) * (3 - len(parts))


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: macos-deployment-target.py HOST SDK")
    host, sdk = sys.argv[1:]
    try:
        print(min((host, sdk), key=version))
    except ValueError as exc:
        raise SystemExit(str(exc))


if __name__ == "__main__":
    main()
