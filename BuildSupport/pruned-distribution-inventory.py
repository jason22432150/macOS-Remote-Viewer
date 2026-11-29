#!/usr/bin/env python3
"""Derive review-required evidence for the exact mounted pruned test-only DMG."""
import argparse
import copy
import importlib.util
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("package_pruned", HERE / "package-pruned-candidate.py")
pruned = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pruned)
inv, ev = pruned.inv, pruned.ev
SCOPE = "pruned-candidate-test-only"

def signed_rows(files, group):
    return [{"path": name, "sha256": row["signed_sha256"]}
            for name, row in sorted(files.items()) if row["group"] == group]

def derive(parent, original, reduced, observed, removed, package, project_licenses):
    """Pure reconciliation; inherited evidence never means a legal conclusion."""
    if parent["scope"] != "candidate-test-only" or parent["release_ready"] is not False:
        raise ValueError("unexpected parent inventory scope")
    if parent["review_queue"] != inv.review.make_review(parent, project_licenses):
        raise ValueError("parent review queue differs from verified evidence")
    bg, bf = inv.inventory(original)
    rg, rf = inv.inventory(reduced)
    if pruned.prune_bom(original, removed, observed) != reduced:
        raise ValueError("pruned BOM differs from exact expected inventory")
    dropped = sorted(set(bg) - set(rg))
    if (package["scope"] != pruned.SCOPE or package["release_ready"] is not False
            or package["mounted_copy_verified"] is not True
            or package["removed_files"] != list(removed)
            or package["removed_groups"] != dropped
            or package["original_macho_count"] != len(bf)
            or package["retained_macho_count"] != len(rf)
            or parent["signed_file_count"] != len(bf)):
        raise ValueError("package and inventory mismatch")
    parent_rows = {}
    for row in parent["components"]:
        ref = row["component"]
        if ref in parent_rows:
            raise ValueError("duplicate parent component")
        if row["signed_files"] != signed_rows(bf, ref):
            raise ValueError("parent signed file mismatch")
        parent_rows[ref] = row
    cocoa = {ref for ref in parent_rows if ref.startswith("cocoaspice:")}
    if len(cocoa) != 1 or set(parent_rows) != set(bg) | cocoa:
        raise ValueError("parent component coverage mismatch")
    if not {inv.MODIFIED, "app-origin-unverified"} <= set(rg):
        raise ValueError("required source or app group lost")
    rows = []
    for ref in sorted(set(rg) | cocoa):
        row = copy.deepcopy(parent_rows[ref])
        row["signed_files"] = signed_rows(rf, ref)
        rows.append(row)
    result = {"schema":1, "scope":SCOPE, "release_ready":False,
              "signed_file_count":len(rf), "components":rows,
              "removed_signed_file_groups":dropped,
              "limitations":["Inherited verified parent source/notice/recipe evidence, not a fresh source build.",
                             "Removed groups have no remaining signed Mach-O in this inventory; static code and arbitrary runtime loading are not ruled out.",
                             "GStreamer remains and its build inputs and obligations still require review.",
                             "No GPL-free, complete corresponding source, license conclusion or release approval."]}
    result["review_queue"] = inv.review.make_review(result, project_licenses)
    return result

def main():
    parser = argparse.ArgumentParser()
    for name in ("runtime", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    args = parser.parse_args()
    root = args.runtime.resolve()
    parent_path = root / "distribution-inventory.json"
    original_path = inv.only(root / "candidate-package", "*.bom.json")
    reduced_path = inv.only(root / "pruned-dmg/package", "*.bom.json")
    original_dmg = inv.only(root / "candidate-package", "*.dmg")
    reduced_dmg = inv.only(root / "pruned-dmg/package", "*.dmg")
    package_path = root / "pruned-dmg/pruned-package-evidence.json"
    closure_path = root / "closure-experiment/closure-evidence.json"
    graph_path = root / "ffmpeg-linkage-evidence.json"
    read = lambda p: json.loads(p.read_text())
    parent, original, reduced, package, graph = map(read,
        (parent_path, original_path, reduced_path, package_path, graph_path))
    original_app = root / "mounted-copy" / pruned.APP
    app = root / "pruned-dmg/mounted-copy" / pruned.APP
    if ev.linkage.inspect(original_app, original_path) != graph:
        raise ValueError("original graph changed")
    initial, extra, _ = pruned.closure.plan(graph)
    removed = initial + extra
    if parent["evidence_sha256"]["candidate_bom"] != ev.digest(original_path):
        raise ValueError("parent SBOM binding mismatch")
    for key, path in (("original_sbom_sha256", original_path), ("pruned_sbom_sha256", reduced_path),
                      ("original_dmg_sha256", original_dmg), ("pruned_dmg_sha256", reduced_dmg),
                      ("closure_report_sha256", closure_path), ("linkage_evidence_sha256", graph_path)):
        if package[key] != ev.digest(path):
            raise ValueError("pruned package digest mismatch: " + key)
    if package["runtime_input"] != "mounted-copy/" + pruned.APP:
        raise ValueError("unexpected runtime input")
    observed = pruned.observe(app, original, removed, graph)
    pruned.dmg.validator.verify_inventory(reduced, app)
    result = derive(parent, original, reduced, observed, removed, package, inv.review.project_license_files(HERE.parent))
    result["evidence_sha256"] = {key:ev.digest(path) for key,path in (
        ("parent_inventory",parent_path),("original_bom",original_path),("pruned_bom",reduced_path),
        ("original_dmg",original_dmg),("pruned_dmg",reduced_dmg),("pruned_package",package_path),
        ("closure_report",closure_path),("linkage",graph_path))}
    result["inherited_parent_evidence_sha256"] = copy.deepcopy(parent["evidence_sha256"])
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(result, handle, indent=2, sort_keys=True)
        handle.write("\n")
    print("MRV_PRUNED_DISTRIBUTION_REVIEW " + json.dumps({
        "signed_files":result["signed_file_count"], "review_components":len(result["components"]),
        "removed_groups":result["removed_signed_file_groups"],
        "task_counts":result["review_queue"]["task_counts"],"release_ready":False},sort_keys=True),flush=True)

if __name__ == "__main__":
    main()
