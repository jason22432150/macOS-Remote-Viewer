import contextlib
from dataclasses import replace
import io
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import qxl_preferred as qxl


def mode(width, height):
    return qxl.Size(width, height)


def verbose_randr(current="1024x768", preferred="1280x800", refresh="60.00"):
    sizes = {
        "1920x1080": "0x63",
        "1280x800": "0x27a",
        "1280x720": "0x268",
        "1024x768": "0x74",
        "800x600": "0x76",
    }
    if preferred is not None:
        sizes.setdefault(preferred, "0x345")
    width, height = current.split("x")
    txt = f"Screen 0: minimum 320 x 200, current {width} x {height}, maximum 8192 x 8192\n"
    txt += (f"Virtual-1 connected {current}+0+0 ({sizes[current]}) normal (normal left inverted right x axis y axis) 0mm x 0mm\n"
            "        CRTC:       0\n"
            "        Transform:  1.000000 0.000000 0.000000\n"
            "                    0.000000 1.000000 0.000000\n"
            "                    0.000000 0.000000 1.000000\n")
    for label, xid in sizes.items():
        flags = (" *current" if label == current else "") + (" +preferred" if label == preferred else "")
        width, height = label.split("x")
        hz = refresh if label == current else "60.00"
        txt += (f"  {label} ({xid}) 83.707MHz -HSync +VSync{flags}\n"
                f"        h: width  {width} start 1352 end 1480 total 1680 skew 0 clock 49.83KHz\n"
                f"        v: height  {height} start 803 end 809 total 831 clock {hz}Hz\n")
    return txt + "Virtual-2 disconnected (normal left inverted right x axis y axis)\n"


KALI_ORPHAN = """Screen 0: minimum 320 x 200, current 1280 x 720, maximum 8192 x 8192
Virtual-1 connected 1280x720+0+0 (0x268) normal (normal left inverted right x axis y axis) 0mm x 0mm
        Identifier: 0x43
        CRTC:       0
        CRTCs:      0
        Transform:  1.000000 0.000000 0.000000
                    0.000000 1.000000 0.000000
                    0.000000 0.000000 1.000000
        hotplug_mode_update: 0
  1280x800 (0x27a) 83.707MHz -HSync +VSync +preferred
        h: width  1280 start 1352 end 1480 total 1680 skew   0 clock  49.83KHz
        v: height  800 start  803 end  809 total  831           clock  59.96Hz
  1280x800 (0x5f) 83.500MHz -HSync +VSync +preferred
        h: width  1280 start 1352 end 1480 total 1680 skew   0 clock  49.70KHz
        v: height  800 start  803 end  809 total  831           clock  59.81Hz
  1280x800 (0x60) 71.000MHz +HSync -VSync +preferred
        h: width  1280 start 1328 end 1360 total 1440 skew   0 clock  49.31KHz
        v: height  800 start  803 end  809 total  823           clock  59.91Hz
  1280x720 (0x64) 74.500MHz -HSync +VSync
        h: width  1280 start 1344 end 1472 total 1664 skew 0 clock 44.77KHz
        v: height 720 start 723 end 728 total 748 clock 60.00Hz
Virtual-2 disconnected (normal left inverted right x axis y axis)
Virtual-3 disconnected (normal left inverted right x axis y axis)
Virtual-4 disconnected (normal left inverted right x axis y axis)
  1280x720 (0x268) 74.648MHz -HSync +VSync
        h: width 1280 start 1344 end 1472 total 1664 skew 0 clock 44.86KHz
        v: height 720 start 723 end 728 total 748 clock 59.97Hz
"""


class ActualKaliTests(unittest.TestCase):
    def test_active_orphan_does_not_hide_the_next_advertised_preferred_size(self):
        state = qxl.parse_randr(KALI_ORPHAN, "Virtual-1", "test-card")
        self.assertEqual((state.active.size, state.active.xid, state.active.refresh),
                         (mode(1280, 720), "0x268", "59.97"))
        self.assertEqual((state.preferred.size, state.preferred.xid, state.preferred.refresh),
                         (mode(1280, 800), "0x27a", "59.96"))

class ParseTests(unittest.TestCase):
    def parse(self, raw, name="Virtual-1"):
        return qxl.parse_randr(raw, name, "test-card")

    def test_normal_active_pair_records_stable_id_size_and_refresh(self):
        state = self.parse(verbose_randr())
        self.assertEqual(state.active, qxl.Timing(mode(1024, 768), "0x74", "60.00"))
        self.assertEqual(state.preferred, qxl.Timing(mode(1280, 800), "0x27a", "60.00"))

    def test_missing_or_unsafe_preferred_is_not_a_valid_target(self):
        self.assertIsNone(self.parse(verbose_randr(preferred=None)).preferred)
        self.assertIsNone(self.parse(verbose_randr(preferred="7200x4200")).preferred)

    def test_preferred_of_another_output_cannot_become_target(self):
        raw = KALI_ORPHAN
        first, remaining = raw.split("  1280x800 (0x27a)", 1)
        modes, tail = remaining.split("Virtual-2 disconnected", 1)
        tail = tail.replace("Virtual-3 disconnected", "  1280x800 (0x27a)" + modes + "Virtual-3 disconnected", 1)
        state = self.parse(first + "Virtual-2 disconnected" + tail)
        self.assertIsNone(state.preferred)

    def test_two_preferred_sizes_are_ambiguous(self):
        bad = verbose_randr().replace("1920x1080 (0x63) 83.707MHz -HSync +VSync",
                                      "1920x1080 (0x63) 83.707MHz -HSync +VSync +preferred")
        with self.assertRaises(qxl.Refused):
            self.parse(bad)

    def test_output_must_be_expected_unique_active_and_untransformed(self):
        raw = verbose_randr()
        cases = [
            (raw, "Virtual-2"),
            (raw.replace("        CRTC:       0\n", ""), "Virtual-1"),
            (raw + "        CRTC:       1\n", "Virtual-1"),
            (raw + "HDMI-1 connected 1024x768+0+0 (0x74) normal\n", "Virtual-1"),
            (raw.replace("(0x74) normal", "(0x74) left", 1), "Virtual-1"),
            (raw.replace("current 1024 x 768", "current 800 x 600"), "Virtual-1"),
            (raw.replace("Transform:  1.000000", "Transform:  1.500000"), "Virtual-1"),
            (raw.replace("clock 60.00Hz", "clock unknownHz"), "Virtual-1"),
            (raw.replace("        h: width  1024", "        h: width  1280"), "Virtual-1"),
        ]
        for sample, name in cases:
            with self.subTest(sample=sample.splitlines()[:2], name=name):
                with self.assertRaises(qxl.Refused):
                    self.parse(sample, name)

    def test_orphan_only_if_id_unique_size_matches_and_no_conflicting_current(self):
        a = KALI_ORPHAN
        corrupt = [
            a.replace("(0x268) normal", "(0x269) normal", 1),
            a.replace("(0x27a) 83.707MHz", "(unknown) 83.707MHz", 1),
            a.replace("1280x720 (0x64)", "1280x720 (0x268)", 1),
            a.replace("1280x720 (0x64) 74.500MHz -HSync +VSync",
                      "1280x720 (0x64) 74.500MHz -HSync +VSync *current", 1),
            a.replace("1280x720 (0x268) 74.648MHz -HSync +VSync",
                      "1280x720 (0x268) 74.648MHz -HSync +VSync +preferred", 1),
            a.replace("height 720 start 723 end 728 total 748 clock 59.97Hz",
                      "height 721 start 723 end 728 total 748 clock 59.97Hz", 1),
        ]
        for invalid in corrupt:
            with self.subTest(input=invalid.splitlines()[-3:]):
                with self.assertRaises(qxl.Refused):
                    self.parse(invalid)

    def test_argument_is_verified_preferred_xid_not_an_ambiguous_name(self):
        state = self.parse(KALI_ORPHAN)
        calls = []

        class FixtureXRandR(qxl.LocalXRandR):
            def __init__(self):
                pass

            def _run(self, *args):
                calls.append(args)

        FixtureXRandR().apply(state.name, state.preferred)
        self.assertEqual(calls, [("--output", "Virtual-1", "--mode", "0x27a")])
        with self.assertRaises(qxl.Refused):
            FixtureXRandR().apply(state.name, qxl.Timing(mode(1280, 800), "1280x800", "59.96"))
        self.assertEqual(len(calls), 1)


class GuardTests(unittest.TestCase):
    def test_platform_privilege_and_display_guard(self):
        env = {"DISPLAY": ":0.0", "XDG_SESSION_TYPE": "x11"}
        qxl.check_session("Linux", 1000, env)
        for system, uid, settings in [
            ("Darwin", 501, env), ("Linux", 0, env),
            ("Linux", 1000, {"DISPLAY": ":0", "XDG_SESSION_TYPE": "wayland"}),
            ("Linux", 1000, {**env, "DISPLAY": "localhost:10.0"}),
            ("Linux", 1000, {**env, "DISPLAY": ":0.1"}),
            ("Linux", 1000, {"DISPLAY": ":0"}),
        ]:
            with self.subTest(system=system, uid=uid, settings=settings):
                with self.assertRaises(qxl.Refused):
                    qxl.check_session(system, uid, settings)

    def test_sysfs_requires_single_real_qxl_virtual_connector(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            qxl_driver = root / "drivers" / "qxl"
            qxl_driver.mkdir(parents=True)
            other_driver = root / "drivers" / "virtio_gpu"
            other_driver.mkdir()
            endpoint = root / "card0-Virtual-1"
            endpoint.mkdir()
            (endpoint / "status").write_text("connected\n")
            device = root / "card0" / "device"
            device.mkdir(parents=True)
            (device / "driver").symlink_to(qxl_driver)
            name, identity = qxl.discover_qxl(root)
            self.assertEqual((name, identity), ("Virtual-1", str(endpoint.resolve())))

            other = root / "card0-Virtual-2"
            other.mkdir()
            (other / "status").write_text("connected\n")
            with self.assertRaises(qxl.Refused):
                qxl.discover_qxl(root)
            (other / "status").write_text("disconnected\n")
            (device / "driver").unlink()
            (device / "driver").symlink_to(other_driver)
            with self.assertRaises(qxl.Refused):
                qxl.discover_qxl(root)

    def test_bare_and_explicit_check_only_observe_with_supported_adapter(self):
        state = qxl.parse_randr(verbose_randr(), "Virtual-1", "test-card")

        class SafeReader:
            def read(self):
                return state

            def apply(self, *args):
                self.fail("read-only check attempted to change display")

        for args in ([], ["--check"]):
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                self.assertEqual(qxl.execute(args, SafeReader), 0)
            self.assertIn("active 1024x768", stdout.getvalue())
            self.assertIn("preferred 1280x800", stdout.getvalue())


class WatchTests(unittest.TestCase):
    def simulate(self, states, apply_ok=True):
        # Run real watcher policy with controlled X11 reads and setters.
        steps = iter(states)
        applied = []
        messages = []

        def read():
            try:
                return next(steps)
            except StopIteration:
                raise KeyboardInterrupt from None

        def apply(name, target):
            applied.append((name, target))
            if not apply_ok:
                raise qxl.Refused("synthetic XRandR failure")

        stopped = None
        try:
            qxl.watch(read, apply, lambda: None, messages.append)
        except qxl.Refused as exc:
            stopped = str(exc)
        except KeyboardInterrupt:
            pass
        return applied, stopped, messages

    def setUp(self):
        self.initial = qxl.parse_randr(verbose_randr(), "Virtual-1", "test-card")
        self.selected = qxl.Timing(mode(1280, 720), "0x268", "59.97")
        self.new = replace(self.initial, preferred=self.selected)
        self.actual = replace(self.new, active=self.selected)

    def test_startup_never_applies_existing_mismatch(self):
        self.assertEqual(self.simulate([self.initial] * 8)[0], [])

    def test_new_preferred_stabilizes_then_changes_and_reads_back_once(self):
        requests, stopped, messages = self.simulate(
            [self.initial, self.new, self.new, self.new, self.actual, self.actual])
        self.assertEqual(requests, [("Virtual-1", self.selected)])
        self.assertIsNone(stopped)
        self.assertTrue(any("Applied 1280x720" in item for item in messages))

    def test_following_two_sizes_does_not_falsely_stop_if_the_active_mode_is_orphaned(self):
        orphan = qxl.parse_randr(KALI_ORPHAN, "Virtual-1", "test-card")
        final = replace(orphan, active=orphan.preferred)
        requests, stopped, messages = self.simulate([
            self.initial, self.new, self.new, self.new, self.actual,
            orphan, orphan, orphan, final,
        ])
        self.assertIsNone(stopped)
        self.assertEqual(requests, [("Virtual-1", self.selected), ("Virtual-1", orphan.preferred)])
        self.assertEqual([m for m in messages if m.startswith("Applied")],
                         ["Applied 1280x720 to Virtual-1.", "Applied 1280x800 to Virtual-1."])

    def test_preferred_timing_only_change_does_not_change_the_active_mode(self):
        timing_only = replace(self.initial, preferred=replace(self.initial.preferred, xid="0x2a"))
        self.assertEqual(self.simulate([self.initial, timing_only, timing_only, timing_only])[0], [])

    def test_new_preferred_from_no_initial_hint_can_be_applied(self):
        self.assertEqual(self.simulate(
            [replace(self.initial, preferred=None), self.new, self.new, self.new, self.actual]
        )[0], [("Virtual-1", self.selected)])

    def test_flapping_and_changed_final_precondition_do_not_write(self):
        self.assertEqual(self.simulate(
            [self.initial, self.new, self.initial, self.new, self.new, self.initial]
        )[0], [])

    def test_observed_manual_dimensions_or_refresh_change_stops(self):
        for changed in (replace(self.new, active=qxl.Timing(mode(800, 600), "0x76", "60.00")),
                        replace(self.new, active=replace(self.new.active, refresh="59.97")),
                        replace(self.new, active=replace(self.new.active, xid="0x99"))):
            with self.subTest(changed=changed):
                requests, stop, _ = self.simulate([self.initial, self.new, self.new, changed])
                self.assertEqual(requests, [])
                self.assertIn("Active mode changed", stop)

    def test_output_generation_change_stops(self):
        requests, stop, _ = self.simulate([self.initial, replace(self.new, identity="other-card")])
        self.assertEqual(requests, [])
        self.assertIn("Display changed", stop)

    def test_refused_or_unapplied_write_does_not_repeat(self):
        for write_ok in (True, False):
            with self.subTest(write_ok=write_ok):
                requests, stop, messages = self.simulate(
                    [self.initial, self.new, self.new, self.new, self.new, self.new], write_ok)
                self.assertIsNotNone(stop)
                self.assertEqual(requests, [("Virtual-1", self.selected)])
                self.assertFalse(any("Applied 1280x720" in item for item in messages))


class CLIRejectionTests(unittest.TestCase):
    def test_cli_has_help_and_no_arbitrary_output_override(self):
        entry = Path(qxl.__file__)
        helps = subprocess.run([sys.executable, entry, "--help"], text=True, capture_output=True)
        self.assertEqual(helps.returncode, 0)
        self.assertIn("--watch", helps.stdout)
        denied = subprocess.run([sys.executable, entry, "--watch", "--output", "Virtual-2"],
                                text=True, capture_output=True)
        self.assertEqual(denied.returncode, 2)

    def test_cli_cannot_write_for_remote_or_wayland_display(self):
        entry = Path(qxl.__file__)
        for env in ({"DISPLAY": "localhost:10", "XDG_SESSION_TYPE": "x11"},
                    {"DISPLAY": ":0", "XDG_SESSION_TYPE": "wayland"}):
            check = subprocess.run([sys.executable, entry, "--watch"], env=env, text=True,
                                   capture_output=True)
            self.assertEqual(check.returncode, 1)
            self.assertIn("QXL helper:", check.stderr)
            self.assertNotIn("Applied", check.stdout)


if __name__ == "__main__":
    unittest.main()
