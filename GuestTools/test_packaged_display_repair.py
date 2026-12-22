from pathlib import Path
import hashlib
import json
import subprocess
import tempfile
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT/"BuildSupport/package-guest-repair.py"

class RepairKits(unittest.TestCase):
    def run_build(self,*args):
        return subprocess.run(["python3",str(BUILD),*args],capture_output=True,text=True)

    def test_zip_bytes_are_repeatable_pinned_source_licensed_and_exclude_drivers(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            revision = "a"*40
            archives = []
            for label in ("a","b"):
                build = self.run_build("--output",str(root/label),"--source-commit",revision,"--linux-only")
                self.assertEqual(build.returncode,0,build.stderr)
                path = root/label/"MacRemoteViewer-GuestRepair-Kali-X11.zip"
                archives.append(path.read_bytes())
                sha = hashlib.sha256(archives[-1]).hexdigest()
                self.assertEqual((path.parent/(path.name+".sha256")).read_text().split(),[sha,path.name])
                with ZipFile(path) as result:
                    self.assertIsNone(result.testzip())
                    self.assertEqual(set(result.namelist()),{"LICENSE","README.md","manifest.json","qxl_preferred.py","install_qxl_preferred.py"})
                    m = json.loads(result.read("manifest.json"))
                    self.assertEqual(m["sourceCommit"],revision)
                    self.assertEqual(m["platform"],"kali-x11-qxl")
                    for n,h in m["files"].items():
                        self.assertEqual(h,hashlib.sha256(result.read(n)).hexdigest())
                    self.assertEqual(result.read("LICENSE"),(ROOT/"LICENSE").read_bytes())
            self.assertEqual(archives[0],archives[1])

    def test_untrusted_source_argument_has_no_output(self):
        with tempfile.TemporaryDirectory() as directory:
            result = self.run_build("--output",directory,"--source-commit","bad commit","--linux-only")
            self.assertNotEqual(result.returncode,0)
            self.assertEqual(list(Path(directory).iterdir()),[])

    def test_offline_app_guide_matches_guest_kits_and_pinned_windows_media(self):
        sheet = (ROOT/"MacRemoteViewer/App/QXLInstallSheet.swift").read_text()
        self.assertIn("DisplayRepairManual(",sheet)
        guide = sheet.split("private struct DisplayRepairManual: View {",1)[1]
        docs = (ROOT/"docs/windows-qxl-driver.md").read_text()
        import re
        for target in ["virtio-win-0.1.302.iso","spice-qxl-wddm-dod-0.21-no-MSIs.zip"]:
            url = next(u for u in re.findall(r"https://[^\s)]+",docs) if u.endswith("/"+target))
            self.assertIn(url,guide)
        pin = re.search(r"MSI.*?固定 SHA-256 \x60([a-f0-9]{64})\x60", docs, re.S)
        self.assertIsNotNone(pin)
        self.assertIn(pin.group(1),guide)
        exporter=(ROOT/"BuildSupport/windows-display-repair-local.swift").read_text()
        for option in ["InstallService","Install"]:
            self.assertIn("$"+option,exporter)
            self.assertIn("Repair-Display.ps1 -"+option,guide)
        for step in ["--check","--install --yes","--uninstall --yes"]:
            self.assertIn("install_qxl_preferred.py "+step,guide)
        self.assertNotIn("/actions/runs/",guide)
        self.assertNotIn("QXLManagement",guide)
