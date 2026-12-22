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
