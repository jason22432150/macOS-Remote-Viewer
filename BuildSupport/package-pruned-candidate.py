#!/usr/bin/env python3
"""Pack the isolated pruned clone into a test-only DMG with an exact SBOM."""
import argparse
import copy
import importlib.util
import json
import subprocess
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
closure = load("closure", "ffmpeg-closure-experiment.py")
ev = closure.ev
inv = ev.linkage.inventory
pack = ev.pack
dmg = load("verify_dmg", "verify-dmg.py")
APP = "Mac Remote Viewer.app"
SCOPE = "pruned-candidate-test-only; distribution review incomplete"
MUTABLE = {"mrv:size-bytes"}

def prune_bom(original, removed, observed):
    """Preserve provenance and grouping, update only signed hashes and size.
    Observed is a freshly inspected retained-file inventory."""
    before_groups, before = inv.inventory(original)
    removed = set(removed)
    if not removed or not removed < set(before) or set(observed) != set(before) - removed:
        raise ValueError("pruned SBOM coverage mismatch")
    if inv.properties(original["metadata"]).get("mrv:distribution-scope") != "candidate-test-only; distribution review incomplete":
        raise ValueError("unexpected original SBOM scope")
    result = copy.deepcopy(original)
    def prune(item):
        if item["type"] == "file":
            name = item["name"]
            if name in removed:
                return None
            new = observed[name]
            item["hashes"] = [{"alg": "SHA-256", "content": new["signed_sha256"]}]
            for prop in item["properties"]:
                if prop["name"] == "mrv:size-bytes":
                    prop["value"] = str(new["bytes"])
            return item
        item["components"] = [child for raw in item["components"] if (child := prune(raw)) is not None]
        return item if item["components"] else None
    result["components"] = [item for raw in result["components"] if (item := prune(raw)) is not None]
    for prop in result["metadata"]["properties"]:
        if prop["name"] == "mrv:distribution-scope":
            prop["value"] = SCOPE
    after_groups, after = inv.inventory(result)
    if set(after) != set(observed) or set(after_groups) != {before[name]["group"] for name in observed}:
        raise ValueError("pruned component group mismatch")
    for name, row in after.items():
        old = before[name]
        if row["group"] != old["group"] or row["signed_sha256"] != observed[name]["signed_sha256"]:
            raise ValueError("pruned file identity mismatch")
        if {k:v for k,v in row["properties"].items() if k not in MUTABLE} != {
                k:v for k,v in old["properties"].items() if k not in MUTABLE}:
            raise ValueError("retained provenance changed")
        if row["properties"].get("mrv:size-bytes") != str(observed[name]["bytes"]):
            raise ValueError("pruned file size mismatch")
    if after_groups.get(inv.MODIFIED) != [inv.TARGET]:
        raise ValueError("modified spice provenance lost")
    return result

def observe(app, original, removed, graph):
    _, files = inv.inventory(original)
    expected = set(files) - set(removed)
    if {p.relative_to(app).as_posix() for p in pack.iter_macho_files(app)} != expected:
        raise ValueError("actual pruned Mach-O set mismatch")
    observed = {}
    for name in sorted(expected):
        p = app / name
        if p.is_symlink() or not p.resolve().is_relative_to(app.resolve()):
            raise ValueError("unsafe retained file path")
        loads, rpaths = ev.linkage.parse_commands(subprocess.check_output(
            ["otool", "-arch", "arm64", "-l", str(p)], text=True, timeout=20))
        old = graph["nodes"][name]
        if loads != [{k:v for k,v in e.items() if k != "target"} for e in old["loads"]] or rpaths != old["rpaths"]:
            raise ValueError("retained Mach-O commands changed: " + name)
        if subprocess.check_output(["lipo", "-archs", str(p)], text=True).strip() != files[name]["properties"]["mrv:architectures"]:
            raise ValueError("retained architecture changed")
        observed[name] = {"signed_sha256": ev.digest(p), "bytes": p.stat().st_size}
    return observed

def run(original_app, pruned_app, original_bom, original_dmg, graph_path, closure_report, output):
    original_app, pruned_app = original_app.resolve(), pruned_app.resolve()
    if original_app == pruned_app:
        raise ValueError("must use separate pruned clone")
    graph = json.loads(graph_path.read_text())
    if ev.linkage.inspect(original_app, original_bom) != graph:
        raise ValueError("original signed linkage changed")
    initial, extra, roots = closure.plan(graph)
    removed = initial + extra
    proof = json.loads(closure_report.read_text())
    if (proof["scope"] != "isolated-ffmpeg-closure-test-only" or proof["release_ready"] is not False
            or proof["candidate_sbom_sha256"] != ev.digest(original_bom)
            or proof["linkage_evidence_sha256"] != ev.digest(graph_path)
            or proof["initial_removed"] != initial or proof["additional_removed"] != extra
            or proof["roots"] != roots or proof["startup"] != "passed"):
        raise ValueError("closure evidence binding mismatch")
    expected_removed = [{"path": name, "component": graph["nodes"][name]["component"],
                         "signed_sha256": graph["nodes"][name]["signed_sha256"],
                         "bytes": (original_app / name).stat().st_size} for name in removed]
    if proof["removed_files"] != expected_removed:
        raise ValueError("removed file evidence mismatch")
    if proof["retained_macho_count"] != len(graph["nodes"]) - len(removed):
        raise ValueError("retained count mismatch")
    original = json.loads(original_bom.read_text())
    if original_dmg.with_suffix(".dmg.sha256").read_text().split() != [ev.digest(original_dmg), original_dmg.name]:
        raise ValueError("original DMG checksum mismatch")
    if original_bom.with_suffix(".json.sha256").read_text().split() != [ev.digest(original_bom), original_bom.name]:
        raise ValueError("original SBOM checksum mismatch")
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(pruned_app)], check=True, timeout=60)
    pack.verify_no_host_paths(pruned_app)
    observed = observe(pruned_app, original, removed, graph)
    bom = prune_bom(original, removed, observed)
    output.mkdir()
    dist = output / "package"
    dist.mkdir()
    bom_path = dist / ("MacRemoteViewer-" + pack.app_version(pruned_app) + "-arm64-pruned-candidate-test-only.bom.json")
    bom_path.write_text(json.dumps(bom, indent=2, ensure_ascii=False)+"\n")
    bom_path.with_suffix(".json.sha256").write_text(f"{ev.digest(bom_path)}  {bom_path.name}\n")
    dmg.validator.verify_inventory(bom, pruned_app)
    image = pack.make_dmg(pruned_app, dist, bom_path, candidate_test_only=True)
    # Give this image its own test-only filename and checksum; never upload the image.
    renamed = dist / (bom_path.name.removesuffix(".bom.json") + ".dmg")
    if renamed.exists():
        raise ValueError("unexpected output collision")
    image.with_suffix(".dmg.sha256").unlink()
    image.rename(renamed)
    image = renamed
    image.with_suffix(".dmg.sha256").write_text(f"{ev.digest(image)}  {image.name}\n")
    subprocess.run(["hdiutil", "verify", str(image)], check=True, timeout=120)
    copied = output / "mounted-copy" / APP
    copied.parent.mkdir()
    with tempfile.TemporaryDirectory(prefix="mrv-pruned-dmg-") as raw:
        mount = Path(raw) / "mount"
        mount.mkdir()
        subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-noautoopen",
                        "-mountpoint", str(mount), str(image)], check=True, timeout=120)
        try:
            mounted = dmg.verify_mounted(mount, bom_path)
            subprocess.run(["ditto", str(mounted), str(copied)], check=True, timeout=120)
        finally:
            subprocess.run(["hdiutil", "detach", str(mount)], check=True, timeout=120)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", str(copied)], check=True, timeout=60)
    dmg.validator.verify_inventory(bom, copied)
    if observe(copied, original, removed, graph) != observed:
        raise ValueError("mounted pruned inventory changed")
    work = output / "startup"
    work.mkdir()
    ev.startup(copied, work)
    factories = ev.factory_probe(copied, output / "factory-probe")
    if factories != proof["factories"]:
        raise ValueError("mounted pruned factory result changed")
    ev.verify_original(original_app, graph)
    if observe(pruned_app, original, removed, graph) != observed:
        raise ValueError("pruned input changed")
    groups_before, _ = inv.inventory(original)
    groups_after, _ = inv.inventory(bom)
    report = {"schema":1, "scope":SCOPE, "release_ready":False,
              "original_dmg_sha256":ev.digest(original_dmg), "original_sbom_sha256":ev.digest(original_bom),
              "closure_report_sha256":ev.digest(closure_report), "linkage_evidence_sha256":ev.digest(graph_path),
              "pruned_dmg_sha256":ev.digest(image), "pruned_sbom_sha256":ev.digest(bom_path),
              "original_dmg_bytes":original_dmg.stat().st_size, "pruned_dmg_bytes":image.stat().st_size,
              "original_macho_count":len(graph["nodes"]), "retained_macho_count":len(observed),
              "removed_groups":sorted(set(groups_before)-set(groups_after)), "removed_files":removed,
              "mounted_copy_verified":True,"startup":"passed","factory_registry":"unchanged",
              "runtime_input":"mounted-copy/"+APP,
              "limitations":["SBOM covers signed bundled Mach-O, not static code or all assets.",
                             "Original notices retained conservatively, not license clearance.",
                             "Test-only DMG retained on runner, not a release or notarized app."]}
    (output/"pruned-package-evidence.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
    print("MRV_PRUNED_DMG_EVIDENCE_OK "+json.dumps(report,sort_keys=True),flush=True)

def main():
    parser = argparse.ArgumentParser()
    for name in ("original-app","pruned-app","original-bom","original-dmg","linkage","closure-report","output"):
        parser.add_argument("--"+name,type=Path,required=True)
    a = parser.parse_args()
    run(a.original_app,a.pruned_app,a.original_bom,a.original_dmg,a.linkage,a.closure_report,a.output)

if __name__ == "__main__":
    main()
