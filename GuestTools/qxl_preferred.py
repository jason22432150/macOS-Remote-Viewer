#!/usr/bin/env python3
"""Opt-in preferred-mode following for a local single-output Linux QXL X11 guest."""

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import time
from typing import Optional

XRANDR = "/usr/bin/xrandr"
DRM = Path("/sys/class/drm")
VIRTUAL = re.compile(r"Virtual-[1-9][0-9]{0,2}")
CARD_CONNECTOR = re.compile(r"(card[0-9]+)-(.+)")
SCREEN = re.compile(r"Screen 0: minimum [0-9]+ x [0-9]+, current ([0-9]{1,4}) x ([0-9]{1,4}), maximum [0-9]+ x [0-9]+")
OUTPUT = re.compile(r"(\S+) (connected|disconnected|unknown connection)(?: (.*))?")
XID = r"0x[0-9a-f]{1,8}"
AT_ORIGIN = re.compile(
    rf"(?:primary )?([0-9]{{1,4}})x([0-9]{{1,4}})\+0\+0 \(({XID})\) normal"
    r" \(normal left inverted right x axis y axis\)(?: [0-9]+mm x [0-9]+mm)?"
)
DIMENSIONS = re.compile(r"([1-9][0-9]{1,3})x([1-9][0-9]{1,3})")
MODE = re.compile(rf"  (\S+) \(({XID})\) +[0-9]+\.[0-9]{{3}}MHz(?: (.*))?")
HORIZONTAL = re.compile(r"\s+h: width\s+([0-9]{1,4})\s+start .+")
VERTICAL = re.compile(r"\s+v: height\s+([0-9]{1,4})\s+start .+?\s+clock\s+([0-9]{1,3}\.[0-9]{2})Hz\s*")
CRTC = re.compile(r"\s+CRTC:\s+([0-9]{1,3})\s*")
MATRIX_ROW = re.compile(r"\s*(-?[0-9]+\.[0-9]{6})\s+(-?[0-9]+\.[0-9]{6})\s+(-?[0-9]+\.[0-9]{6})\s*")
MAX_OUTPUT = 64 * 1024
INTERVAL = 1.25


class Refused(Exception):
    """A check failed; do not try another display or mode."""


@dataclass(frozen=True)
class Size:
    width: int
    height: int

    def __str__(self):
        return f"{self.width}x{self.height}"

    def supported(self):
        return 320 <= self.width <= 4096 and 200 <= self.height <= 2160


@dataclass(frozen=True)
class Timing:
    size: Size
    xid: str
    refresh: str


@dataclass(frozen=True)
class Reading:
    name: str
    identity: str
    crtc: int
    active: Timing
    preferred: Optional[Timing]  # None if absent or outside the supported bounds


def check_session(system, uid, environ):
    if system != "Linux" or uid <= 0:
        raise Refused("Run as a non-root Linux desktop user.")
    if environ.get("XDG_SESSION_TYPE") != "x11":
        raise Refused("This helper requires a logged-in X11 session, not Wayland.")
    if not re.fullmatch(r":[0-9]{1,5}(?:\.0)?", environ.get("DISPLAY", "")):
        raise Refused("This helper requires a local X11 DISPLAY on screen 0.")


def discover_qxl(root=DRM):
    """Select only a single connected connector driven by kernel QXL."""
    connected = []
    try:
        for node in root.iterdir():
            info = CARD_CONNECTOR.fullmatch(node.name)
            if not info:
                continue
            status = (node / "status").read_text(encoding="ascii").strip()
            if status not in ("connected", "disconnected"):
                raise Refused("A DRM connector has an unknown state.")
            if status == "connected":
                connected.append((info.group(1), info.group(2), node))
        if len(connected) != 1:
            raise Refused("Expected exactly one connected DRM display.")
        card, name, node = connected[0]
        if not VIRTUAL.fullmatch(name) or (root / card / "device" / "driver").resolve(strict=True).name != "qxl":
            raise Refused("The connected display is not driven by QXL.")
        return name, str(node.resolve(strict=True))
    except (OSError, UnicodeError, RuntimeError) as exc:
        raise Refused("Could not verify the QXL display in Linux DRM.") from exc


def parse_randr(raw, expected, identity):
    """Verify one XRandR verbose snapshot, including an active mode not listed on its output."""
    if len(raw) > MAX_OUTPUT or not VIRTUAL.fullmatch(expected):
        raise Refused("The XRandR display could not be verified.")
    lines = raw.splitlines()
    header = SCREEN.fullmatch(lines[0]) if lines else None
    if not header:
        raise Refused("Expected one local XRandR screen.")
    sections = []
    for line in lines[1:]:
        if not line:
            continue
        if line[0].isspace() and sections:
            sections[-1][3].append(line)
            continue
        output = OUTPUT.fullmatch(line)
        if not output or output[2] == "unknown connection":
            raise Refused("The XRandR output list was not recognized.")
        sections.append((output[1], output[2] == "connected", output[3] or "", []))

    connected = [section for section in sections if section[1]]
    if len(connected) != 1 or connected[0][0] != expected:
        raise Refused("Expected exactly the matching connected QXL output.")
    _, _, geometry, selected = connected[0]
    placement = AT_ORIGIN.fullmatch(geometry)
    desktop = Size(*(int(n) for n in header.groups()))
    if not placement or Size(int(placement[1]), int(placement[2])) != desktop:
        raise Refused("The QXL output is inactive, rotated, offset, panned or scaled.")
    active_xid = placement[3]

    crtcs = [(name, int(match[1])) for name, _, _, rows in sections for line in rows
             if (match := CRTC.fullmatch(line))]
    if len(crtcs) != 1 or crtcs[0][0] != expected:
        raise Refused("Expected exactly one active XRandR CRTC.")
    transforms = [index for index, line in enumerate(selected) if line.lstrip().startswith("Transform:")]
    if len(transforms) != 1 or transforms[0] + 2 >= len(selected):
        raise Refused("Could not verify the unscaled XRandR transform.")
    s = transforms[0]
    matrix = [MATRIX_ROW.fullmatch(selected[s].split(":", 1)[1]),
              MATRIX_ROW.fullmatch(selected[s + 1]), MATRIX_ROW.fullmatch(selected[s + 2])]
    if not all(matrix) or tuple(tuple(float(value) for value in row.groups()) for row in matrix) != (
            (1, 0, 0), (0, 1, 0), (0, 0, 1)):
        raise Refused("A non-identity or unknown XRandR transform is not supported.")

    active = []
    preferred = []
    for name, _, _, rows in sections:
        for index, line in enumerate(rows):
            m = MODE.fullmatch(line)
            if not m:
                if line.startswith("  ") and {"+preferred", "*current"}.intersection(line.split()):
                    raise Refused("Could not parse a marked XRandR mode.")
                continue
            label, xid, flags = m[1], m[2], (m[3] or "").split()
            current = "*current" in flags
            preferred_here = name == expected and "+preferred" in flags
            if current and (name != expected or xid != active_xid):
                raise Refused("XRandR current-mode flags disagree with the active ID.")
            if xid != active_xid and not preferred_here:
                continue
            if flags.count("*current") > 1 or flags.count("+preferred") > 1:
                raise Refused("XRandR reported duplicate current or preferred flags.")
            if xid == active_xid and name != expected and "+preferred" in flags:
                raise Refused("XRandR lists the active mode as preferred on another output.")
            dim = DIMENSIONS.fullmatch(label)
            h = HORIZONTAL.fullmatch(rows[index + 1]) if index + 1 < len(rows) else None
            v = VERTICAL.fullmatch(rows[index + 2]) if index + 2 < len(rows) else None
            if not dim or not h or not v or int(xid, 16) == 0 or float(v[2]) <= 0:
                raise Refused("Could not verify the XRandR mode ID, size or refresh rate.")
            size = Size(int(h[1]), int(v[1]))
            if size != Size(int(dim[1]), int(dim[2])):
                raise Refused("XRandR mode dimensions disagree.")
            timing = Timing(size, xid, v[2])
            if xid == active_xid:
                active.append(timing)
            if preferred_here:
                preferred.append(timing)

    # XRandR prints modes removed from all output lists at the end with neither
    # flag. Such a mode can still be active, but may never be a resize target.
    if len(active) != 1 or active[0].size != desktop:
        raise Refused("Could not cross-check the active QXL mode ID, size and refresh rate.")
    if len({p.size for p in preferred}) > 1 or len({p.xid for p in preferred}) != len(preferred):
        raise Refused("XRandR advertises ambiguous preferred modes.")
    hint = preferred[0] if preferred and preferred[0].size.supported() else None
    return Reading(expected, identity, crtcs[0][1], active[0], hint)


class LocalXRandR:
    """The only I/O boundary. No commands, file paths or display names supplied by the CLI."""

    def __init__(self):
        environ = os.environ
        check_session(platform.system(), getattr(os, "geteuid", lambda: -1)(), environ)
        self.environ = {key: environ[key] for key in ("DISPLAY", "XAUTHORITY", "HOME") if key in environ}
        self.environ["LC_ALL"] = "C"

    def _run(self, *arguments):
        try:
            result = subprocess.run([XRANDR, *arguments], env=self.environ,
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=3, check=True)
            if len(result.stdout) > MAX_OUTPUT:
                raise Refused("XRandR output exceeded the diagnostic limit.")
            return result.stdout.decode("ascii")
        except FileNotFoundError as exc:
            raise Refused("Install your distribution's xrandr tool at /usr/bin/xrandr.") from exc
        except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
            raise Refused("XRandR did not complete successfully on the local display.") from exc

    def read(self):
        name, identity = discover_qxl()
        return parse_randr(self._run("--verbose"), name, identity)

    def apply(self, name, timing):
        if (not VIRTUAL.fullmatch(name) or not timing.size.supported()
                or not re.fullmatch(XID, timing.xid) or int(timing.xid, 16) == 0):
            raise Refused("The selected QXL display or mode is outside the helper's limits.")
        self._run("--output", name, "--mode", timing.xid)


def watch(read, apply, wait, tell):
    previous = read()
    pending = None
    tell(f"Watching {previous.name}; current {previous.active.size}. Ctrl+C stops.")

    def display_key(state):
        return state.name, state.identity, state.crtc

    def guard(state):
        if display_key(state) != display_key(previous):
            raise Refused("Display changed; nothing else was applied.")
        if state.active != previous.active:
            raise Refused("Active mode changed outside the helper; stop to preserve it.")

    while True:
        wait()
        state = read()
        guard(state)
        target = state.preferred
        if target is None or (previous.preferred and target.size == previous.preferred.size):
            pending = None
            continue
        if target.size == state.active.size:
            previous = state
            pending = None
            continue
        if pending != target:
            pending = target
            continue

        # A second stable sample preceded this final read. Do not race a new
        # preferred hint or undo a manual change observed here.
        checked = read()
        guard(checked)
        if checked != state:
            pending = None
            continue
        if not target.size.supported():
            raise Refused("The requested size is outside the helper's limits.")
        apply(checked.name, target)
        observed = read()
        if display_key(observed) != display_key(checked) or observed.active != target:
            raise Refused("The requested mode ID, size and refresh were not confirmed; no retry.")
        tell(f"Applied {observed.active.size} to {observed.name}.")
        # If the next preferred hint arrived while applying, don't swallow it.
        previous = Reading(observed.name, observed.identity, observed.crtc, observed.active, target)
        pending = None


def execute(argv=None, create_display=LocalXRandR):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_mutually_exclusive_group()
    commands.add_argument("--check", action="store_true", help="check only (default)")
    commands.add_argument("--watch", action="store_true", help="follow later, stable preferred sizes")
    options = parser.parse_args(argv)
    try:
        display = create_display()
        if options.watch:
            watch(display.read, display.apply, lambda: time.sleep(INTERVAL),
                  lambda message: print(message, flush=True))
        else:
            state = display.read()
            preferred = state.preferred.size if state.preferred else "unavailable or outside limits"
            print(f"QXL {state.name}: active {state.active.size}, preferred {preferred}.")
    except Refused as exc:
        print(f"QXL helper: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. The helper will make no further changes.")
    return 0


if __name__ == "__main__":
    sys.exit(execute())
