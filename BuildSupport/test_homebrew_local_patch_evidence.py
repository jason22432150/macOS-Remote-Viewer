import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch
spec=importlib.util.spec_from_file_location("local_patch",Path(__file__).with_name("homebrew-local-patch-evidence.py"))
mod=importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class LocalPatchTests(unittest.TestCase):
    def test_exact_bottle_strip(self):
        raw=b'class Glib < Formula\n\n  bottle do\n    rebuild 1\n    sha256 arm64_sequoia: "abc"\n  end\n\n  patch do\n    file "Patches/glib/hardcoded-paths.diff"\n  end\nend\n'
        self.assertEqual(mod.without_bottle(raw),raw.replace(b'  bottle do\n    rebuild 1\n    sha256 arm64_sequoia: "abc"\n  end\n\n',b''))
        with self.assertRaises(ValueError):
            mod.without_bottle(raw.replace(b"rebuild 1",b"system 'unexpected'"))
    def test_match_and_no_receipt_proof(self):
        formula=b'  bottle do\n    sha256 arm64_sequoia: "abc"\n  end\n\n    file "Patches/glib/hardcoded-paths.diff"\n'
        installed=mod.without_bottle(formula)
        receipt={"source":{"tap":"homebrew/core","versions":{"stable":"2.90.1"},"tap_git_head":None}}
        data=b"fixture diff"
        with patch.object(mod,"CANDIDATES",{"fixture":mod.blob(formula)}),patch.object(mod,"PATCH_BLOB",mod.blob(data)):
            result=mod.compare(installed,receipt,{"fixture":formula},data)
            self.assertEqual(result["status"],"historical-formula-match")
            self.assertIsNone(result["receipt_tap_git_head"])
            self.assertFalse(result["release_ready"])
            result=mod.compare(installed+b"# edit\n",receipt,{"fixture":formula},data)
            self.assertEqual(result["status"],"historical-candidate-only")
            with self.assertRaises(ValueError):
                mod.compare(installed,receipt,{"fixture":formula},data+b"x")

if __name__=="__main__":
    unittest.main()
