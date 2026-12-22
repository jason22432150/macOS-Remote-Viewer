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


def randr(current="1024x768", preferred="1280x800", refresh="60.00"):
    rows = {
        "2560x1600": "59.99",
        "1920x1080": "60.00",
        "1280x800": "59.96 59.81 59.91",
        "1280x720": "59.97 60.00",
        "1024x768": "60.00",
        "800x600": "60.00",
    }
    if preferred is not None:
        rows.setdefault(preferred, "60.00")
    if current is not None:
        rows.setdefault(current, refresh)
    size = current.replace("x", " x ") if current else "320 x 200"
    txt = f"Screen 0: minimum 320 x 200, current {size}, maximum 8192 x 8192\n"
    txt += f"Virtual-1 connected primary {current}+0+0 (normal left inverted right x axis y axis) 0mm x 0mm\n" if current else "Virtual-1 connected (normal left inverted right x axis y axis)\n"
    for label, timing in rows.items():
        if label == current:
            timing = refresh + "*" + ("+" if label == preferred else "")
        elif label == preferred:
            timing = " ".join(rate + "+" for rate in timing.split())
        txt += f"   {label}   {timing}\n"
    return txt + "Virtual-2 disconnected (normal left inverted right x axis y axis)\n"


class ParseTests(unittest.TestCase):
    def test_three_plus_rates_are_one_preferred_size_not_three_modes(self):
        state = qxl.parse_randr(randr(), "Virtual-1", "test-card")
        self.assertEqual(state.preferred, mode(1280, 800))
        self.assertEqual(state.active, mode(1024, 768))
        self.assertEqual(state.refresh, "60.00")

    def test_kali_preferred_line_with_space_between_refresh_and_plus(self):
        raw = randr().replace("   1280x800   59.96+ 59.81+ 59.91+",
                              "   1280x800    59.96 +   59.81 +   59.91 +")
        state = qxl.parse_randr(raw, "Virtual-1", "test-card")
        self.assertEqual(state.active, mode(1024, 768))
        self.assertEqual(state.preferred, mode(1280, 800))
        for flags in ("*+", "* +", " * +", " *+"):
            with self.subTest(flags=flags):
                applied = randr("1280x800", "1280x800", "59.96").replace("59.96*+", "59.96" + flags)
                state = qxl.parse_randr(applied, "Virtual-1", "test-card")
                self.assertEqual((state.active, state.preferred, state.refresh),
                                 (mode(1280, 800), mode(1280, 800), "59.96"))

    def test_detached_flags_must_follow_one_numeric_rate_without_duplicates(self):
        for flags in ("+ 59.96", "59.96+ +", "59.96 ++", "59.96* *", "+ 59.96 +", "59.96+ bad+"):
            with self.subTest(flags=flags):
                raw = randr().replace("59.96+ 59.81+ 59.91+", flags)
                with self.assertRaises(qxl.Refused):
                    qxl.parse_randr(raw, "Virtual-1", "test-card")
        with self.assertRaises(qxl.Refused):
            qxl.parse_randr(randr().replace("59.96+", "59.96* +"), "Virtual-1", "test-card")

    def test_preferred_absent_can_be_observed_but_never_guessed(self):
        self.assertIsNone(qxl.parse_randr(randr(preferred=None), "Virtual-1", "test-card").preferred)

    def test_preferred_over_size_is_not_a_valid_target(self):
        self.assertIsNone(qxl.parse_randr(randr(preferred="7200x4200"), "Virtual-1", "test-card").preferred)

    def test_two_preferred_sizes_are_ambiguous(self):
        with self.assertRaises(qxl.Refused):
            qxl.parse_randr(randr().replace("   1920x1080   60.00", "   1920x1080   60.00+"), "Virtual-1", "test-card")

    def test_output_must_be_expected_unique_and_active(self):
        cases = [
            (randr(), "Virtual-2"),
            (randr(current=None), "Virtual-1"),
            (randr() + "HDMI-1 connected 1024x768+0+0 (normal left inverted right x axis y axis)\n", "Virtual-1"),
            (randr().replace("+0+0 (normal", "+0+0 left (normal", 1), "Virtual-1"),
            (randr().replace("current 1024 x 768", "current 800 x 600"), "Virtual-1"),
            (randr().replace("   1024x768   60.00*", "   1024x768   60.00"), "Virtual-1"),
            (randr().replace("   1280x800   ", "   --off   "), "Virtual-1"),
        ]
        for raw, name in cases:
            with self.subTest(raw=raw.splitlines()[0], name=name):
                with self.assertRaises(qxl.Refused):
                    qxl.parse_randr(raw, name, "test-card")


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
        state = qxl.parse_randr(randr(), "Virtual-1", "test-card")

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
        self.initial = qxl.parse_randr(randr(), "Virtual-1", "test-card")
        self.new = replace(self.initial, preferred=mode(1280, 720))
        self.actual = replace(self.new, active=mode(1280, 720), refresh="59.97")

    def test_startup_never_applies_existing_mismatch(self):
        self.assertEqual(self.simulate([self.initial] * 8)[0], [])

    def test_new_preferred_stabilizes_then_changes_and_reads_back_once(self):
        requests, stopped, messages = self.simulate(
            [self.initial, self.new, self.new, self.new, self.actual, self.actual])
        self.assertEqual(requests, [("Virtual-1", mode(1280, 720))])
        self.assertIsNone(stopped)
        self.assertTrue(any("Applied 1280x720" in item for item in messages))

    def test_new_preferred_from_no_initial_hint_can_be_applied(self):
        self.assertEqual(self.simulate(
            [replace(self.initial, preferred=None), self.new, self.new, self.new, self.actual]
        )[0], [("Virtual-1", mode(1280, 720))])

    def test_flapping_and_changed_final_precondition_do_not_write(self):
        self.assertEqual(self.simulate(
            [self.initial, self.new, self.initial, self.new, self.new, self.initial]
        )[0], [])

    def test_observed_manual_dimensions_or_refresh_change_stops(self):
        for changed in (replace(self.new, active=mode(800, 600)), replace(self.new, refresh="59.97")):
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
                self.assertEqual(requests, [("Virtual-1", mode(1280, 720))])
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
