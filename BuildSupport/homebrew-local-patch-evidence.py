#!/usr/bin/env python3
"""Collect historical GLib tap patch candidates; do not infer bottle build commit."""
import argparse
import hashlib
import importlib.util
import json
import re
import tempfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("recipes", HERE / "homebrew-recipe-evidence.py")
recipes = importlib.util.module_from_spec(spec)
spec.loader.exec_module(recipes)
ARCHIVE = "homebrew-local-patch-evidence.zip"
VERSION = "2.90.1"
FORMULA = "Formula/g/glib.rb"
PATCH = "Patches/glib/hardcoded-paths.diff"
PATCH_BLOB = "d5d114a87a2b6497fcafac6d92b7836f871d7e5c"
# Independently observed historical Git file identities, not receipt provenance.
CANDIDATES = {
    "68093a0680c21eb19fb034af0d8c5104848315e7": "b53f090f68bcfbda7fa6d14a7851a92eca009991",
    "c2fbbeaadf3568ffc20420b99271069b0ed467a4": "c1e03c2d01a419dca096c4f0333e1880ce9bb988",
}
LIMIT = 256 * 1024

def blob(raw):
    return hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()

def without_bottle(raw):
    # Homebrew API installed recipes omit bottle declarations. Strip exactly
    # one top-level literal bottle block, never arbitrary formula edits.
    pattern = rb'(?m)^  bottle do\n(?:[ ]{4}(?:rebuild [0-9]+|sha256 [^\n]+)\n)+  end\n\n'
    out, count = re.subn(pattern, b"", raw)
    if count != 1:
        raise ValueError("unexpected historical bottle declaration")
    return out

def compare(installed, receipt, formulas, patch):
    source = receipt.get("source", {})
    if source.get("tap") != "homebrew/core" or source.get("versions", {}).get("stable") != VERSION:
        raise ValueError("unexpected GLib receipt")
    if set(formulas) != set(CANDIDATES) or blob(patch) != PATCH_BLOB:
        raise ValueError("historical patch identity mismatch")
    declaration = b'    file "Patches/glib/hardcoded-paths.diff"\n'
    if installed.count(declaration) != 1:
        raise ValueError("unexpected installed local patch declaration")
    for rev, data in formulas.items():
        if blob(data) != CANDIDATES[rev] or data.count(declaration) != 1:
            raise ValueError("historical formula identity mismatch")
    matching = sorted(rev for rev, raw in formulas.items() if without_bottle(raw) == installed)
    return {"schema":1,"release_ready":False,"formula":"glib","version":VERSION,
            "status":"historical-formula-match" if matching else "historical-candidate-only",
            "matching_revisions":matching,"receipt_tap_git_head":source.get("tap_git_head"),
            "installed_formula_sha256":hashlib.sha256(installed).hexdigest(),
            "patch_path":PATCH,"patch_git_blob":PATCH_BLOB,
            "patch_sha256":hashlib.sha256(patch).hexdigest(),
            "candidate_formula_blobs":CANDIDATES,
            "limitations":["Historical Git file identity, not the installed bottle build commit.",
                           "Only exact formula equality after removing bottle metadata is a match.",
                           "Patch application, prefix substitution and complete corresponding source remain unverified."]}

def installed(bom,native,recipe):
    report = recipes.verify(recipe,bom,native)
    rows = [row for row in report["packages"] if row["formula"] == "glib"]
    if len(rows) != 1 or rows[0]["version"] != VERSION:
        raise ValueError("unexpected GLib version; review pinned candidates")
    with zipfile.ZipFile(recipe) as archive:
        return archive.read(f"glib/{VERSION}/formula.rb"), json.loads(archive.read(f"glib/{VERSION}/INSTALL_RECEIPT.json"))

def binding(bom,native,recipe):
    return {**recipes.binding(bom,native),"installed_recipe_sha256":recipes.digest(recipe)}

def fetch(rev,path,want):
    if rev not in CANDIDATES or path not in (FORMULA,PATCH):
        raise ValueError("unexpected historical source URL")
    url = f"https://raw.githubusercontent.com/Homebrew/homebrew-core/{rev}/{path}"
    with urllib.request.urlopen(url,timeout=30) as response:
        if response.geturl() != url:
            raise ValueError("historical source redirect")
        raw = response.read(LIMIT+1)
    if not raw or len(raw)>LIMIT or blob(raw)!=want:
        raise ValueError("historical source blob mismatch")
    return raw

def verify(path,bom,native,recipe):
    formula, receipt = installed(bom,native,recipe)
    manifest = recipes.build.verify_source_bundle(path,binding(bom,native,recipe))
    names = {"review.json","patch.diff",*(f"formula/{rev}.rb" for rev in CANDIDATES)}
    if set(manifest["members"]) != names or any(x["size"]>LIMIT for x in manifest["members"].values()):
        raise ValueError("local patch archive coverage mismatch")
    with zipfile.ZipFile(path) as archive:
        formulas = {rev:archive.read(f"formula/{rev}.rb") for rev in CANDIDATES}
        report = compare(formula,receipt,formulas,archive.read("patch.diff"))
        if json.loads(archive.read("review.json")) != report:
            raise ValueError("local patch review mismatch")
    return report

def collect(bom,native,recipe,output):
    formula, receipt = installed(bom,native,recipe)
    formulas = {rev:fetch(rev,FORMULA,oid) for rev,oid in CANDIDATES.items()}
    patches = [fetch(rev,PATCH,PATCH_BLOB) for rev in CANDIDATES]
    if patches[0]!=patches[1]:
        raise ValueError("historical patch bytes differ")
    report = compare(formula,receipt,formulas,patches[0])
    with tempfile.TemporaryDirectory(prefix="mrv-glib-patch-") as raw:
        root = Path(raw)
        entries = {}
        for name,data in {"review.json":(json.dumps(report,sort_keys=True,indent=2)+"\n").encode(),
                          "patch.diff":patches[0],
                          **{f"formula/{rev}.rb":data for rev,data in formulas.items()}}.items():
            target = root/name
            target.parent.mkdir(parents=True,exist_ok=True)
            target.write_bytes(data)
            entries[name]=target
        recipes.build.write_source_bundle(output,entries,binding(bom,native,recipe))
    print("MRV_LOCAL_PATCH_CANDIDATE "+json.dumps(verify(output,bom,native,recipe),sort_keys=True),flush=True)

def main():
    p=argparse.ArgumentParser()
    for name in ("bom","native-manifest","recipes","output"):
        p.add_argument("--"+name,type=Path,required=True)
    a=p.parse_args()
    collect(a.bom,a.native_manifest,a.recipes,a.output)

if __name__=="__main__":
    main()
