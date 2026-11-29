#!/usr/bin/env python3
"""Bounded high-resolution decode comparison; measurements are process-local."""
import argparse
import importlib.util
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("small", HERE / "gst-compressed-decode-evidence.py")
small = importlib.util.module_from_spec(spec)
spec.loader.exec_module(small)
PROFILES = {"1080p": (1920, 1080, 30), "1440p": (2560, 1440, 30), "4k": (3840, 2160, 30)}

def cases():
    return [(profile, codec) for profile in PROFILES
            for codec in (small.CASES if profile == "1080p" else ("h264", "h265"))]

def fixture(codec, profile, output, pattern="split"):
    width, height, frames = profile
    encoder, fmt, *_ = small.CASES[codec]
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
           f"color=c=red:s={width}x{height}:r=10"]
    if pattern == "split":
        cmd += ["-vf", f"drawbox=x={width//2}:y=0:w={width//2}:h={height}:color=blue:t=fill"]
    elif pattern != "solid":
        raise ValueError("unknown fixture pattern")
    cmd += ["-frames:v", str(frames), "-an", "-threads", "2",
            "-pix_fmt", "yuvj420p" if codec == "mjpeg" else "yuv420p", "-c:v", encoder]
    if codec == "h264":
        cmd += ["-preset", "ultrafast", "-tune", "zerolatency"]
    elif codec == "h265":
        cmd += ["-preset", "ultrafast", "-x265-params", "pools=none:frame-threads=1:log-level=error"]
    elif codec in ("vp8", "vp9"):
        cmd += ["-deadline", "realtime", "-lag-in-frames", "0", "-cpu-used", "6"]
    subprocess.run([*cmd, "-f", fmt, str(output)], check=True, timeout=120)
    if not 0 < output.stat().st_size <= 32 * 1024 * 1024:
        raise ValueError("unexpected high-resolution fixture size")

def main():
    parser = argparse.ArgumentParser()
    for name in ("baseline", "reduced", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir()
    variants = {"baseline": args.baseline.resolve(), "no-libav": args.reduced.resolve()}
    probes = {}
    for label, app in variants.items():
        exe = root / (label + "-probe")
        probes[label] = (exe, small.compile_probe(app, exe))
    rows, controls, default_controls, nv12_rows, edge_rows = [], [], [], [], []
    for name, codec in cases():
        profile = PROFILES[name]
        path = root / f"{name}-{codec}.fixture"
        fixture(codec, profile, path)
        sha = small.ev.digest(path)
        runs = [("baseline", small.CASES[codec][4]), ("no-libav", small.CASES[codec][5])]
        if codec in ("h264", "h265"):
            runs.append(("no-libav", "vtdec_hw"))
        for label, decoder in runs:
            exe, libraries = probes[label]
            result = small.decode(variants[label], exe, libraries, path, codec, decoder,
                                  root / f"{name}-{codec}-{label}-{decoder}", label == "no-libav", profile,
                                  resampler="nearest")
            if small.ev.digest(path) != sha:
                raise ValueError("fixture changed")
            rows.append({"profile": name, "codec": codec, "variant": label,
                         "fixture_sha256": sha, **result})
            print("MRV_HIGH_RES_DECODE " + json.dumps(rows[-1], sort_keys=True), flush=True)
            # Preserve original default-converter strict test on all twelve
            # VT paths as separately reported evidence; never count a failure as decoded.
            if decoder in ("vtdec", "vtdec_hw"):
                control = small.decode(variants[label], exe, libraries, path, codec, decoder,
                                       root / f"{name}-{codec}-{label}-{decoder}-default", True, profile)
                if small.ev.digest(path) != sha:
                    raise ValueError("default fixture changed")
                default_controls.append({"profile": name, "codec": codec, "variant": label,
                                         "fixture_sha256": sha, **control})
                print("MRV_HIGH_RES_DEFAULT_CHROMA_CONTROL " + json.dumps(default_controls[-1], sort_keys=True), flush=True)
                for oracle, target in (("nv12", nv12_rows), ("edge-model", edge_rows)):
                    check = small.decode(variants[label], exe, libraries, path, codec, decoder,
                                         root / f"{name}-{codec}-{label}-{decoder}-{oracle}", True, profile,
                                         oracle=oracle)
                    if small.ev.digest(path) != sha:
                        raise ValueError("oracle fixture changed")
                    target.append({"profile": name, "codec": codec, "variant": label,
                                   "fixture_sha256": sha, **check})
                    print("MRV_HIGH_RES_" + ("NV12" if oracle == "nv12" else "RGB_EDGE") +
                          " " + json.dumps(target[-1], sort_keys=True), flush=True)
        path.unlink()
        # Diagnostic controls never replace or exempt the original split-color gate.
        failed = [r for r in rows if r["profile"] == name and r["codec"] == codec
                  and r["variant"] == "no-libav" and r["status"] != "decoded"]
        if codec in ("h264", "h265") and failed:
            control = root / f"{name}-{codec}-solid.fixture"
            fixture(codec, profile, control, pattern="solid")
            control_sha = small.ev.digest(control)
            for row in failed:
                decoder = row["decoder"]
                exe, libraries = probes["no-libav"]
                result = small.decode(variants["no-libav"], exe, libraries, control, codec, decoder,
                                      root / f"{name}-{codec}-solid-{decoder}", True, profile, pattern="solid")
                if small.ev.digest(control) != control_sha:
                    raise ValueError("diagnostic fixture changed")
                controls.append({"profile": name, "codec": codec, "pattern": "solid",
                                 "variant": "no-libav", "fixture_sha256": control_sha, **result})
                print("MRV_HIGH_RES_DIAGNOSTIC_CONTROL " + json.dumps(controls[-1], sort_keys=True), flush=True)
            control.unlink()
    report = {"schema": 1, "scope": "high-resolution-synthetic-decode-test-only",
              "release_ready": False, "results": rows, "diagnostic_controls": controls,
              "default_chroma_controls": default_controls,
              "nv12_oracle_results": nv12_rows, "rgb_edge_oracle_results": edge_rows,
              "strict_rgb_gate": "failed" if any(r["status"] != "decoded" for r in rows) else "passed",
              "limitations": ["30 identical split-color frames per fixture; not real desktop motion or SPICE.",
                              "Strict RGB primary tests explicitly use nearest chroma resampling; default converter controls retain original strict oracle and are reported separately.",
                              "NV12 and bounded single-column RGB edge checks are additional diagnostic oracles, not a pass of the strict RGB gate.",
                              "Wall time includes pipeline start, drain and pixel verification, not pure decode.",
                              "CPU time is process user+system delta; peak RSS is macOS process lifetime maximum.",
                              "vtdec_hw factory is a hardware-only candidate, not independent GPU utilization proof.",
                              "No GPU utilization, sustained FPS, license approval or distribution conclusion."]}
    (root / "high-res-decode-evidence.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")
    # Preserve all standard baseline/native decode gates. Hardware-only
    # failures remain explicit experimental results, never successful decodes.
    if len(nv12_rows) != 12 or len(edge_rows) != 12:
        raise ValueError("incomplete independent oracle coverage")
    if any(r["status"] != "decoded" for r in nv12_rows + edge_rows if r["decoder"] != "vtdec_hw"):
        raise ValueError("required independent oracle failed")
    if any(r["status"] != "decoded" for r in rows if r["decoder"] != "vtdec_hw"):
        raise ValueError("required high-resolution decode failed")

if __name__ == "__main__":
    main()
