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
AT_ORIGIN = re.compile(r"(?:primary )?([0-9]{1,4})x([0-9]{1,4})\+0\+0(?: normal)? \(normal left inverted right x axis y axis\)(?: .*)?")
DIMENSIONS = re.compile(r"([1-9][0-9]{1,3})x([1-9][0-9]{1,3})")
REFRESH = re.compile(r"([0-9]{1,3}(?:\.[0-9]{1,3})?)(\*\+?|\+\*?)?")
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
class Reading:
    name: str
    identity: str
    active: Size
    refresh: str
    preferred: Optional[Size]  # None if absent or outside the supported bounds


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


def flagged_rates(tokens):
    """Accept the xrandr columns for a number, current star and preferred plus."""
    refresh, flags = None, ""
    for token in tokens:
        rate = REFRESH.fullmatch(token)
        if rate:
            if flags:
                yield refresh, flags
            refresh, flags = rate[1], rate[2] or ""
        elif refresh is not None and token in ("*", "+", "*+", "+*"):
            # xrandr pads the current column with a blank when only preferred
            # is set, so a real field can be printed as "59.96 +".
            flags += token
            if flags.count("*") > 1 or flags.count("+") > 1:
                raise Refused("Contradictory XRandR mode flags.")
        else:
            raise Refused("Could not verify the XRandR mode flags.")
    if flags:
        yield refresh, flags


def parse_randr(raw, expected, identity):
    """Parse C-locale xrandr --query; never infer a preferred mode from the list order."""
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
            sections[-1][2].append(line.split())
            continue
        output = OUTPUT.fullmatch(line)
        if not output:
            raise Refused("The XRandR output list was not recognized.")
        if output[2] == "unknown connection":
            raise Refused("An XRandR output has an unknown state.")
        sections.append((output[1], (output[3] or "") if output[2] == "connected" else None, []))

    connected = [section for section in sections if section[1] is not None]
    if len(connected) != 1 or connected[0][0] != expected:
        raise Refused("Expected exactly the matching connected QXL output.")
    _, geometry, rows = connected[0]
    placement = AT_ORIGIN.fullmatch(geometry)
    desktop = Size(*(int(n) for n in header.groups()))
    if not placement or Size(*(int(n) for n in placement.groups())) != desktop:
        raise Refused("The QXL output is inactive, rotated, offset or scaled.")

    preferred = set()
    active = []
    for row in rows:
        if not row:
            continue
        name, *rates = row
        dim = DIMENSIONS.fullmatch(name)
        marked = [rate for rate in rates if "*" in rate or "+" in rate]
        if marked and not dim:
            raise Refused("A current or preferred XRandR mode is not a plain size.")
        if not marked:
            continue
        size = Size(*(int(n) for n in dim.groups()))
        for refresh, flags in flagged_rates(rates):
            if "+" in flags:
                preferred.add(size)
            if "*" in flags:
                active.append((size, refresh))
    if len(active) != 1 or active[0][0] != desktop:
        raise Refused("Could not verify the active QXL mode.")
    if len(preferred) > 1:
        raise Refused("XRandR advertises more than one preferred size.")
    hint = next(iter(preferred), None)
    return Reading(expected, identity, desktop, active[0][1], hint if hint and hint.supported() else None)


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
        return parse_randr(self._run("--query"), name, identity)

    def apply(self, name, size):
        if not VIRTUAL.fullmatch(name) or not size.supported():
            raise Refused("The selected QXL display or mode is outside the helper's limits.")
        self._run("--output", name, "--mode", str(size))


def watch(read, apply, wait, tell):
    previous = read()
    pending = None
    tell(f"Watching {previous.name}; current {previous.active}. Ctrl+C stops.")

    def guard(state):
        if (state.name, state.identity) != (previous.name, previous.identity):
            raise Refused("Display changed; nothing else was applied.")
        if (state.active, state.refresh) != (previous.active, previous.refresh):
            raise Refused("Active mode changed outside the helper; stop to preserve it.")

    while True:
        wait()
        state = read()
        guard(state)
        target = state.preferred
        if target is None or target == previous.preferred:
            pending = None
            continue
        if target == state.active:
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
        if not target.supported():
            raise Refused("The requested size is outside the helper's limits.")
        apply(checked.name, target)
        observed = read()
        if (observed.name, observed.identity) != (checked.name, checked.identity) or observed.active != target:
            raise Refused("The requested size was not confirmed; no retry.")
        tell(f"Applied {observed.active} to {observed.name}.")
        # If the next preferred hint arrived while applying, don't swallow it.
        previous = Reading(observed.name, observed.identity, observed.active, observed.refresh, target)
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
            preferred = state.preferred or "unavailable or outside limits"
            print(f"QXL {state.name}: active {state.active}, preferred {preferred}.")
    except Refused as exc:
        print(f"QXL helper: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nStopped. The helper will make no further changes.")
    return 0


if __name__ == "__main__":
    sys.exit(execute())
