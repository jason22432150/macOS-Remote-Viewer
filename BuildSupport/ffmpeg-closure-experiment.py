#!/usr/bin/env python3
"""Conservative FFmpeg-only dependency closure experiment on an isolated copy."""
import argparse
import importlib.util
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("no_libav", HERE / "ffmpeg-no-libav-experiment.py")
ev = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ev)
ALLOWED = {"x264", "x265", "lame", "mpg123", "dav1d", "svt-av1", "libvmaf", "xz"}
PREFIX = "Contents/Frameworks/"

def plan(evidence):
    initial = set(ev.removal_plan(evidence))
    nodes = evidence["nodes"]
    graph = {name: {edge["target"] for edge in row["loads"] if edge["target"] is not None}
             for name, row in nodes.items()}
    # Every non-Frameworks Mach-O is a potential root, including OpenSSL
    # provider modules, executables and retained GStreamer plugins.
    roots = {name for name in graph if not name.startswith(PREFIX) and name not in initial}
    reachable = ev.linkage.reach(graph, roots)
    if reachable & initial:
        raise ValueError("retained root reaches FFmpeg")
    extra = ev.linkage.reach(graph, initial) - reachable - initial
    allowed = {name for name, row in nodes.items() if name.startswith(PREFIX)
               and row["component"].startswith("homebrew:")
               and row["component"].split(":", 1)[1].split("@", 1)[0] in ALLOWED}
    if not extra or extra != allowed:
        raise ValueError("unexpected FFmpeg orphan set; review before pruning")
    if {nodes[name]["component"].split(":", 1)[1].split("@", 1)[0] for name in extra} != ALLOWED:
        raise ValueError("unexpected orphan component coverage")
    remove = initial | extra
    if any(graph[name] & remove for name in graph.keys() - remove):
        raise ValueError("retained node has removed dependency")
    return sorted(initial), sorted(extra), sorted(roots)

def run(app, bom, graph_path, original_report, output):
    app = app.resolve()
    evidence = json.loads(graph_path.read_text())
    if ev.linkage.inspect(app, bom) != evidence:
        raise ValueError("original signed graph changed")
    initial, extra, roots = plan(evidence)
    previous = json.loads(original_report.read_text())
    if (previous["scope"] != "isolated-no-libav-test-only" or previous["release_ready"] is not False
            or previous["candidate_sbom_sha256"] != ev.digest(bom)
            or previous["linkage_evidence_sha256"] != ev.digest(graph_path)
            or previous["removed"] != initial):
        raise ValueError("no-libav report binding mismatch")
    output.mkdir()
    clone = output / "Mac Remote Viewer.app"
    subprocess.run(["ditto", str(app), str(clone)], check=True, timeout=120)
    ev.verify_original(clone, evidence)
    try:
        remove = initial + extra
        removed = [{"path": name, "component": evidence["nodes"][name]["component"],
                    "signed_sha256": evidence["nodes"][name]["signed_sha256"],
                    "bytes": (clone / name).stat().st_size} for name in remove]
        for name in remove:
            (clone / name).unlink()
        retained = set(evidence["nodes"]) - set(remove)
        if {p.relative_to(clone).as_posix() for p in ev.pack.iter_macho_files(clone)} != retained:
            raise ValueError("pruned inventory mismatch")
        ev.pack.verify_no_host_paths(clone)
        ev.pack.verify_bundle_dependencies(clone)
        ev.pack.sign_app(clone)
        subprocess.run(["codesign", "--verify", "--deep", "--strict", str(clone)], check=True, timeout=60)
        factories = ev.factory_probe(clone, output / "factory-probe")
        if factories != previous["no_libav_factories"]:
            raise ValueError("pruned factory availability changed")
        ev.startup(clone, output)
        report = {"schema": 1, "scope": "isolated-ffmpeg-closure-test-only", "release_ready": False,
                  "candidate_sbom_sha256": ev.digest(bom), "linkage_evidence_sha256": ev.digest(graph_path),
                  "no_libav_report_sha256": ev.digest(original_report), "roots": roots,
                  "initial_removed": initial, "additional_removed": extra, "removed_files": removed,
                  "additional_removed_bytes": sum(row["bytes"] for row in removed if row["path"] in extra),
                  "total_removed_bytes": sum(row["bytes"] for row in removed),
                  "retained_macho_count": len(retained), "factories": factories, "startup": "passed",
                  "limitations": ["Static closure is not proof against arbitrary runtime dlopen.",
                                  "Only isolated copy, not production packaging or a release SBOM.",
                                  "Byte counts are uncompressed removed files, not DMG savings.",
                                  "No GPL-free or license clearance claim."]}
        (output / "closure-evidence.json").write_text(json.dumps(report, indent=2, sort_keys=True)+"\n")
        print("MRV_FFMPEG_CLOSURE_EXPERIMENT_OK "+json.dumps(report, sort_keys=True), flush=True)
    finally:
        ev.verify_original(app, evidence)

def main():
    parser = argparse.ArgumentParser()
    for name in ("app", "bom", "linkage", "original-report", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    args = parser.parse_args()
    run(args.app, args.bom, args.linkage, args.original_report, args.output)

if __name__ == "__main__":
    main()
