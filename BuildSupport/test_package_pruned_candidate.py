import copy
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("pruned", Path(__file__).with_name("package-pruned-candidate.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class PrunedBOMTests(unittest.TestCase):
    def fixture(self):
        def file(name, extra=()):
            return {"type":"file","bom-ref":"file:"+name,"name":name,
                    "hashes":[{"alg":"SHA-256","content":"a"*64}],
                    "properties":[{"name":k,"value":v} for k,v in
                                  [("mrv:bundle-path",name),("mrv:size-bytes","10"),*extra]]}
        def library(name, version, names):
            return {"type":"library","bom-ref":"homebrew:"+name+"@"+version,
                    "name":name,"version":version,"components":[file(p,[
                        ("mrv:formula",name),("mrv:version",version),("mrv:source-sha256","b"*64)]) for p in names]}
        return {"metadata":{"properties":[{"name":"mrv:distribution-scope",
                  "value":"candidate-test-only; distribution review incomplete"}]},
                "components":[file("Contents/MacOS/main"),
                    {"type":"library","bom-ref":mod.inv.MODIFIED,"name":"modified spice","version":"0.43",
                     "components":[file(mod.inv.TARGET,[("mrv:source-evidence-sha256","c"*64)])]},
                    library("ffmpeg","1",["Contents/Frameworks/avcodec"]),
                    library("gstreamer","1",["Contents/Resources/libav","Contents/Resources/vpx"])]}
    def test_prune_groups_and_keep_provenance(self):
        orig=self.fixture()
        before=copy.deepcopy(orig)
        removed=["Contents/Frameworks/avcodec","Contents/Resources/libav"]
        _, files=mod.inv.inventory(orig)
        observed={p:{"signed_sha256":"d"*64,"bytes":12} for p in files if p not in removed}
        new=mod.prune_bom(orig,removed,observed)
        groups, retained=mod.inv.inventory(new)
        self.assertEqual(orig,before)
        self.assertNotIn("homebrew:ffmpeg@1",groups)
        self.assertEqual(groups["homebrew:gstreamer@1"],["Contents/Resources/vpx"])
        self.assertEqual(retained[mod.inv.TARGET]["properties"]["mrv:source-evidence-sha256"],"c"*64)
        self.assertEqual(retained[mod.inv.TARGET]["signed_sha256"],"d"*64)
        self.assertEqual(retained[mod.inv.TARGET]["properties"]["mrv:size-bytes"],"12")
        self.assertEqual(mod.inv.properties(new["metadata"])["mrv:distribution-scope"],mod.SCOPE)
        del observed["Contents/Resources/vpx"]
        with self.assertRaisesRegex(ValueError,"coverage"):
            mod.prune_bom(orig,removed,observed)

if __name__ == "__main__":
    unittest.main()
