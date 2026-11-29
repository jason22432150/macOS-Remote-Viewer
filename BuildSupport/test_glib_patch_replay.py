import importlib.util
import io
import lzma
import tarfile
import unittest
from unittest.mock import patch
from pathlib import Path
spec = importlib.util.spec_from_file_location("replay", Path(__file__).with_name("glib-patch-replay.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class ReplayTests(unittest.TestCase):
    def fixture(self, duplicate=False, symlink=False):
        stream=io.BytesIO()
        with tarfile.open(fileobj=stream,mode="w") as tar:
            for i,(name,(old,new)) in enumerate(mod.EDITS.items()):
                raw=b"before\n"+old+b"\nafter\n"
                entry=tarfile.TarInfo(mod.ROOT+name)
                if symlink and i==0:
                    entry.type=tarfile.SYMTYPE
                    entry.linkname="/tmp"
                    tar.addfile(entry)
                else:
                    entry.size=len(raw)
                    tar.addfile(entry,io.BytesIO(raw))
                    if duplicate and i==0:
                        tar.addfile(entry,io.BytesIO(raw))
        return lzma.compress(stream.getvalue())
    def test_select_exact_files(self):
        raw=self.fixture()
        with patch.object(mod,"SOURCE_SHA",mod.sha(raw)):
            self.assertEqual(set(mod.selected_sources(raw)),set(mod.EDITS))
        with self.assertRaisesRegex(ValueError,"source archive"):
            mod.selected_sources(raw)
    def test_reject_duplicate_and_symlink(self):
        for raw in (self.fixture(duplicate=True),self.fixture(symlink=True)):
            with patch.object(mod,"SOURCE_SHA",mod.sha(raw)):
                with self.assertRaisesRegex(ValueError,"input member"):
                    mod.selected_sources(raw)
    def test_reject_ambiguous_edit(self):
        for name,(old,new) in mod.EDITS.items():
            self.assertEqual(mod.expected_edit(name,old),new)
            with self.assertRaisesRegex(ValueError,"ambiguous"):
                mod.expected_edit(name,old+old)
    def test_reject_tampered_patch(self):
        with self.assertRaisesRegex(ValueError,"patch identity"):
            mod.replay(b"not source",b"not patch")

if __name__=="__main__":
    unittest.main()
