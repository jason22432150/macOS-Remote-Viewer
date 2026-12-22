import hashlib
import os
from pathlib import Path
import tempfile
import unittest
from install_qxl_preferred import Installer, Refused, HELPER_SHA

CODE = (Path(__file__).resolve().parent/"qxl_preferred.py").read_bytes()

class InstallerSafety(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.home = Path(self.temp.name).resolve()
        os.chmod(self.home,0o700)
        self.installer = Installer(self.home,os.getuid(),CODE)

    def test_exact_live_helper_reused(self):
        self.assertEqual(hashlib.sha256(CODE).hexdigest(),HELPER_SHA)
        with self.assertRaises(Refused):
            Installer(self.home,os.getuid(),CODE+b"altered")

    def test_probe_does_not_create_paths_install_is_idempotent_uninstall_is_own_only(self):
        self.assertEqual(self.installer.state(),"absent")
        self.assertFalse(list(self.home.iterdir()))
        self.installer.change(True)
        self.assertEqual(self.installer.state(),"configured")
        self.assertEqual(self.installer.watcher.read_bytes(),CODE)
        self.assertIn(b"OnlyShowIn=XFCE;",self.installer.autostart.read_bytes())
        self.installer.change(True)
        self.installer.change(False)
        self.assertEqual(self.installer.state(),"absent")

    def test_foreign_file_protects_all_targets(self):
        self.installer.autostart.parent.mkdir(parents=True)
        self.installer.autostart.write_bytes(b"user's original watch launcher")
        with self.assertRaises(Refused): self.installer.change(True)
        with self.assertRaises(Refused): self.installer.change(False)
        self.assertFalse(self.installer.watcher.exists())
        self.assertEqual(self.installer.autostart.read_bytes(),b"user's original watch launcher")

    def test_symlinked_path_and_fifo_refused(self):
        victim = self.home/"private"
        victim.mkdir()
        (self.home/".config").symlink_to(victim)
        with self.assertRaises(Refused): self.installer.state()
        self.assertEqual(list(victim.iterdir()),[])
        (self.home/".config").unlink()
        self.installer.autostart.parent.mkdir(parents=True)
        os.mkfifo(self.installer.autostart)
        with self.assertRaises(Refused): self.installer.state()
