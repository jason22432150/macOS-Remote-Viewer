import importlib.util
from pathlib import Path
import unittest
spec = importlib.util.spec_from_file_location("closure", Path(__file__).with_name("ffmpeg-closure-experiment.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class ClosureTests(unittest.TestCase):
    def evidence(self):
        def row(component, *targets):
            return {"component": component, "loads": [{"target": t} for t in targets]}
        extras = [mod.PREFIX + x for x in sorted(mod.ALLOWED)]
        core = mod.PREFIX + "glib"
        ff = mod.PREFIX + "avcodec"
        provider = "Contents/Resources/ossl-modules/legacy.dylib"
        nodes = {
            mod.ev.linkage.MAIN: row("app", core),
            mod.ev.linkage.SCANNER: row("scanner", core),
            provider: row("provider", core),
            mod.ev.LIBAV: row("plugin", ff),
            ff: row("homebrew:ffmpeg@1", core, *extras),
            core: row("homebrew:glib@1"),
            **{mod.PREFIX+x: row("homebrew:"+x+"@1") for x in mod.ALLOWED}
        }
        return {"scope":"candidate-test-only","release_ready":False,"nodes":nodes,
                "summary":mod.ev.linkage.summarize(nodes)}
    def test_exact_orphans(self):
        e = self.evidence()
        initial, extra, roots = mod.plan(e)
        self.assertEqual(len(initial), 2)
        self.assertEqual(set(extra), {mod.PREFIX+x for x in mod.ALLOWED})
        self.assertIn("Contents/Resources/ossl-modules/legacy.dylib", roots)
    def test_provider_dependency_blocks_pruning(self):
        e = self.evidence()
        e["nodes"]["Contents/Resources/ossl-modules/legacy.dylib"]["loads"].append(
            {"target":mod.PREFIX+"xz"})
        e["summary"] = mod.ev.linkage.summarize(e["nodes"])
        with self.assertRaisesRegex(ValueError,"orphan"):
            mod.plan(e)
    def test_unexpected_orphan_blocks_pruning(self):
        e = self.evidence()
        e["nodes"][mod.PREFIX+"unknown"] = {"component":"homebrew:unknown@1","loads":[]}
        e["nodes"][mod.PREFIX+"avcodec"]["loads"].append({"target":mod.PREFIX+"unknown"})
        e["summary"] = mod.ev.linkage.summarize(e["nodes"])
        with self.assertRaisesRegex(ValueError,"orphan"):
            mod.plan(e)
    def test_unrooted_consumer_blocks_pruning(self):
        e = self.evidence()
        e["nodes"][mod.PREFIX+"unknown"] = {"component":"homebrew:unknown@1",
                                           "loads":[{"target":mod.PREFIX+"xz"}]}
        e["summary"] = mod.ev.linkage.summarize(e["nodes"])
        with self.assertRaisesRegex(ValueError,"retained node"):
            mod.plan(e)

if __name__ == "__main__":
    unittest.main()
