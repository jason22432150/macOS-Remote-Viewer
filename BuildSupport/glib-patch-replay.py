"""Replay the pinned historical GLib local patch on exact upstream source bytes.

This is source compatibility evidence, not proof of the Homebrew bottle build.
Never extract the full tar, execute its code, or modify the installed keg.
"""
import hashlib
import importlib.util
import io
import lzma
import os
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
def load(name, filename):
    spec = importlib.util.spec_from_file_location(name, HERE / filename)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

local = load("local", "homebrew-local-patch-evidence.py")
upstream = load("upstream", "homebrew-upstream-evidence.py")
SOURCE_URL = "https://download.gnome.org/sources/glib/2.90/glib-2.90.1.tar.xz"
SOURCE_SHA = "93c941aa17d5eb1d53fe838365f29a8b4e539c222a256d974ec8f30fc413e396"
PATCH_SHA = "d846efd0bf62918350da94f850db33b0f8727fece9bfaf8164566e3094e80c97"
ROOT = "glib-2.90.1/"
MAX_TAR = 128 * 1024 * 1024
MAX_FILE = 2 * 1024 * 1024
MAX_ENTRIES = 20000
OLD_PATH = b'"/usr/local/share/:/usr/share/"'
NEW_PATH = b'"@@HOMEBREW_PREFIX@@/share/:/usr/share/"'
OLD_REPO = b"      g_ptr_array_add (repository->typelib_search_path, g_steal_pointer (&typelib_dir));\n"
NEW_REPO = OLD_REPO + b'\n      g_ptr_array_add (repository->typelib_search_path, g_strdup ("@@HOMEBREW_PREFIX@@/lib/girepository-1.0"));\n'
EDITS = {
    "gio/xdgmime/xdgmime.c": (OLD_PATH, NEW_PATH),
    "girepository/girepository.c": (OLD_REPO, NEW_REPO),
    "glib/gutils.c": (OLD_PATH, NEW_PATH),
}

def sha(data):
    return hashlib.sha256(data).hexdigest()

def selected_sources(raw):
    if not raw or len(raw) > upstream.MAX_FILE or sha(raw) != SOURCE_SHA:
        raise ValueError("unexpected GLib source archive")
    with lzma.LZMAFile(io.BytesIO(raw)) as stream:
        data = stream.read(MAX_TAR + 1)
    if len(data) > MAX_TAR:
        raise ValueError("GLib tar expansion limit")
    selected = {}
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
        for index, entry in enumerate(tar):
            if index >= MAX_ENTRIES:
                raise ValueError("GLib tar entry limit")
            if not entry.name.startswith(ROOT):
                continue
            name = entry.name[len(ROOT):]
            if name not in EDITS:
                continue
            if name in selected or not entry.isfile() or not 0 < entry.size <= MAX_FILE:
                raise ValueError("invalid GLib patch input member")
            content = tar.extractfile(entry).read()
            if len(content) != entry.size:
                raise ValueError("truncated GLib patch input")
            selected[name] = content
    if set(selected) != set(EDITS):
        raise ValueError("missing GLib patch input member")
    return selected

def expected_edit(name, data):
    old, new = EDITS[name]
    if data.count(old) != 1:
        raise ValueError("ambiguous GLib patch context: " + name)
    return data.replace(old, new, 1)

def replay(raw, delta):
    if sha(delta) != PATCH_SHA or local.blob(delta) != local.PATCH_BLOB:
        raise ValueError("unexpected GLib patch identity")
    before = selected_sources(raw)
    expected = {name: expected_edit(name, data) for name, data in before.items()}
    env = {k:v for k,v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="")
    with tempfile.TemporaryDirectory(prefix="mrv-glib-patch-replay-") as directory:
        root = Path(directory)
        def git(*args, raw=None):
            return subprocess.check_output(["git", "-c", "core.hooksPath=/dev/null",
                "-c", "core.autocrlf=false", *args], cwd=root, env=env, input=raw, timeout=30)
        git("init", "--object-format=sha1", "--template=")
        for name, data in before.items():
            p = root/name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_bytes(data)
        try:
            git("apply", "--check", "--whitespace=nowarn", "-", raw=delta)
            git("apply", "--whitespace=nowarn", "-", raw=delta)
        except subprocess.CalledProcessError as exc:
            raise ValueError("GLib historical patch replay failed") from exc
        actual = {p.relative_to(root).as_posix() for p in root.rglob("*")
                  if p.is_file() and ".git" not in p.relative_to(root).parts}
        if actual != set(before):
            raise ValueError("unexpected replay output paths")
        rows = []
        for name in sorted(before):
            p = root/name
            if p.is_symlink() or p.read_bytes() != expected[name]:
                raise ValueError("GLib replay output differs from independent edit")
            rows.append({"path":name,"before_sha256":sha(before[name]),
                         "after_sha256":sha(expected[name]),
                         "before_bytes":len(before[name]),"after_bytes":len(expected[name]),
                         "prefix_placeholder_count":expected[name].count(b"@@HOMEBREW_PREFIX@@")})
    return {"schema":1,"status":"historical-patch-replayed",
            "release_ready":False,"source_sha256":SOURCE_SHA,"patch_sha256":PATCH_SHA,
            "modified_files":rows,
            "limitations":["Three exact upstream files and historical patch only.",
                           "Prefix placeholders intentionally preserved; actual build substitution not verified.",
                           "Not a complete modified tree, bottle build reproduction or license conclusion."]}

def verify(bom, native, recipe, source_archive, patch_archive, source_report=None, local_report=None):
    if source_report is None:
        source_report = upstream.verify(source_archive,bom,native,recipe)
    if local_report is None:
        local_report = local.verify(patch_archive,bom,native,recipe)
    if local_report["status"] != "historical-formula-match" or local_report["patch_sha256"] != PATCH_SHA:
        raise ValueError("historical GLib formula not matched")
    rows = [r for r in source_report["packages"] if (r["formula"],r["version"]) == ("glib",local.VERSION)]
    if len(rows) != 1:
        raise ValueError("GLib source row missing")
    row = rows[0]
    candidates = [(pair,download) for pair,download in zip(row["plan"]["literal_source_candidates"],row["downloads"])
                  if pair["url"] == SOURCE_URL and pair["sha256"] == SOURCE_SHA and pair["kind"] == "primary-candidate"]
    if len(candidates) != 1 or candidates[0][1]["status"] != "collected":
        raise ValueError("GLib exact upstream source not collected")
    pair, download = candidates[0]
    member = "glib/" + local.VERSION + "/source-" + str(pair["line"])
    if download["member"] != member:
        raise ValueError("GLib source member mismatch")
    with zipfile.ZipFile(source_archive) as archive:
        if archive.getinfo(member).file_size > upstream.MAX_FILE:
            raise ValueError("GLib source member exceeds limit")
        raw = archive.read(member)
    with zipfile.ZipFile(patch_archive) as archive:
        if archive.getinfo("patch.diff").file_size > local.LIMIT:
            raise ValueError("GLib patch member exceeds limit")
        delta = archive.read("patch.diff")
    result = replay(raw,delta)
    result.update(source_evidence_sha256=local.recipes.digest(source_archive),
                  local_patch_evidence_sha256=local.recipes.digest(patch_archive))
    return result
