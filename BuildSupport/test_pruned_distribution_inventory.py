import copy
import importlib.util
from pathlib import Path
import unittest
from test_package_pruned_candidate import PrunedBOMTests

spec = importlib.util.spec_from_file_location("pruned_inventory", Path(__file__).with_name("pruned-distribution-inventory.py"))
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

class ReviewTests(unittest.TestCase):
    def fixture(self):
        original = PrunedBOMTests().fixture()
        groups, files = mod.inv.inventory(original)
        rows = []
        for ref in sorted(groups):
            row = {"component":ref,"signed_files":mod.signed_rows(files,ref),
                   "license_conclusion":None,"review_status":"required",
                   "corresponding_source_status":"unverified"}
            if ref.startswith("homebrew:"):
                name, version = ref.split(":",1)[1].split("@",1)
                row.update(installed_recipe_evidence={"formula":name,"version":version,"ffmpeg_build_metadata":[]},
                           upstream_source_candidates={"formula":name,"version":version,"downloads":[],
                               "plan":{"literal_source_candidates":[],"literal_license_candidates":[],
                                       "unresolved_declarations":[],"review_hints":[]}},
                           notice_status="candidates-collected",inline_patch_evidence=None)
            elif ref == mod.inv.MODIFIED:
                row["source_evidence_sha256"] = "c"*64
            rows.append(row)
        rows.append({"component":"cocoaspice:"+"d"*40,"signed_files":[],"license_conclusion":None,
                     "review_status":"required","source_evidence_sha256":"e"*64,"overlay_changes":{}})
        parent = {"scope":"candidate-test-only","release_ready":False,
                  "signed_file_count":len(files),"components":rows}
        parent["review_queue"] = mod.inv.review.make_review(parent,[])
        removed = ["Contents/Frameworks/avcodec","Contents/Resources/libav"]
        observed = {p:{"signed_sha256":"f"*64,"bytes":12} for p in files if p not in removed}
        reduced = mod.pruned.prune_bom(original,removed,observed)
        package = {"scope":mod.pruned.SCOPE,"release_ready":False,"mounted_copy_verified":True,
                   "removed_files":removed,"removed_groups":["homebrew:ffmpeg@1"],
                   "original_macho_count":len(files),"retained_macho_count":len(observed)}
        return parent, original, reduced, observed, removed, package, []
    def test_exact_scope_and_unchanged_parent(self):
        args = self.fixture()
        saved = copy.deepcopy(args)
        result = mod.derive(*args)
        self.assertEqual(args,saved)
        self.assertEqual(result["scope"],mod.SCOPE)
        self.assertFalse(result["release_ready"])
        rows = {x["component"]:x for x in result["components"]}
        self.assertNotIn("homebrew:ffmpeg@1",rows)
        self.assertEqual(rows["homebrew:gstreamer@1"]["signed_files"],
                         [{"path":"Contents/Resources/vpx","sha256":"f"*64}])
        self.assertTrue(all(x["license_conclusion"] is None for x in rows.values()))
        self.assertIn("resolve-project-root-license-not-found",result["review_queue"]["task_counts"])
        self.assertIn("resolve-missing-source-bytes",result["review_queue"]["task_counts"])
    def test_reject_tampered_parent_review(self):
        args = self.fixture()
        args[0]["review_queue"]["task_counts"] = {}
        with self.assertRaisesRegex(ValueError,"parent review"):
            mod.derive(*args)
    def test_reject_fake_removal(self):
        args = self.fixture()
        args[5]["removed_groups"].append("homebrew:gstreamer@1")
        with self.assertRaisesRegex(ValueError,"package and inventory"):
            mod.derive(*args)
    def test_reject_parent_hash_mismatch(self):
        args = self.fixture()
        next(x for x in args[0]["components"] if x["signed_files"])["signed_files"][0]["sha256"]="0"*64
        with self.assertRaisesRegex(ValueError,"parent signed file"):
            mod.derive(*args)

if __name__ == "__main__":
    unittest.main()
