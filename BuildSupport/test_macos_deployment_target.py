import subprocess
import sys
import unittest
from pathlib import Path

HELPER = Path(__file__).with_name("macos-deployment-target.py")


class MacDeploymentTargetTests(unittest.TestCase):
    def choose(self, host, sdk):
        return subprocess.run([sys.executable, str(HELPER), host, sdk],
                              capture_output=True, text=True)

    def test_newer_sdk_does_not_exceed_running_os(self):
        result = self.choose("26.6.2", "27.2")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "26.6.2")

    def test_older_sdk_caps_target(self):
        result = self.choose("27.2.1", "26.10")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "26.10")

    def test_numeric_minor_comparison(self):
        result = self.choose("26.10", "26.9")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), "26.9")

    def test_invalid_version_rejected(self):
        self.assertNotEqual(self.choose("26.6beta", "27.2").returncode, 0)
