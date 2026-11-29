#!/usr/bin/env python3
"""Bounded dynamic synthetic decode and four-process concurrency experiment."""
import argparse
import concurrent.futures
import importlib.util
import json
import subprocess
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("small", HERE / "gst-compressed-decode-evidence.py")
small = importlib.util.module_from_spec(spec)
spec.loader.exec_module(small)
PROFILE = (1280, 720, 120)
CODECS = ("h264", "h265")

def fixture(codec, start, path):
    w, h, n = PROFILE
    if start < 0 or start+n > 512:
        raise ValueError("sequence outside bounded frame identifiers")
    raw = path.with_suffix(".yuv")
    try:
        with raw.open("xb") as handle:
            for ident in range(start, start+n):
                bits = [(ident >> i) & 1 for i in range(9)]
                bits.append(sum(bits) % 2)
                for red, blue, width, height in ((81,41,w,h), (90,240,w//2,h//2), (240,110,w//2,h//2)):
                    row = b"".join(bytes([blue if bit else red]) * (width//10) for bit in bits)
                    handle.write(row * height)
        encoder, fmt, *_ = small.CASES[codec]
        cmd = ["ffmpeg", "-nostdin", "-v", "error", "-f", "rawvideo", "-pix_fmt", "yuv420p",
               "-video_size", f"{w}x{h}", "-framerate", "10", "-i", str(raw),
               "-frames:v", str(n), "-an", "-threads", "2", "-c:v", encoder,
               "-preset", "ultrafast", "-crf", "16", "-g", "30", "-bf", "0"]
        if codec == "h264":
            cmd += ["-tune", "zerolatency"]
        else:
            cmd += ["-x265-params", "pools=none:frame-threads=1:log-level=error"]
        subprocess.run([*cmd, "-f", fmt, str(path)], check=True, timeout=120)
    finally:
        raw.unlink(missing_ok=True)
    if not 0 < path.stat().st_size <= 32*1024*1024:
        raise ValueError("unexpected sequence fixture size")

def main():
    parser = argparse.ArgumentParser()
    for name in ("baseline", "reduced", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    args = parser.parse_args()
    root = args.output.resolve()
    root.mkdir()
    apps = {"baseline": args.baseline.resolve(), "no-libav": args.reduced.resolve()}
    probes = {}
    for variant, app in apps.items():
        exe = root / (variant+"-probe")
        probes[variant] = (exe, small.compile_probe(app, exe))
    # Four disjoint frame ID ranges, same compressed bytes across variants.
    fixtures = {}
    for index in range(4):
        codec = CODECS[index%2]
        path = root / f"stream-{index}-{codec}.fixture"
        fixture(codec, index*PROFILE[2], path)
        fixtures[index] = (codec, path, small.ev.digest(path))
    def run(variant, index, batch, barrier=None, hardware=False):
        codec, path, sha = fixtures[index]
        decoder = ("vtdec_hw" if hardware else small.CASES[codec][4 if variant == "baseline" else 5])
        oracle = "sequence-i420" if variant == "baseline" else "sequence-nv12"
        exe, libraries = probes[variant]
        if barrier is not None:
            barrier.wait(timeout=10)
        began = time.monotonic_ns()
        result = small.decode(apps[variant], exe, libraries, path, codec, decoder,
                              root / f"{batch}-{variant}-{index}-{decoder}", variant == "no-libav",
                              PROFILE, pattern="sequence", oracle=oracle, sequence_start=index*PROFILE[2])
        ended = time.monotonic_ns()
        if small.ev.digest(path) != sha:
            raise ValueError("sequence fixture changed")
        return {"batch":batch, "variant":variant, "stream":index, "codec":codec,
                "fixture_sha256":sha, "started_ns":began, "finished_ns":ended, **result}
    rows = []
    for variant in apps:
        for index in range(2):
            rows.append(run(variant,index,"single"))
    for index in range(2):
        rows.append(run("no-libav",index,"hardware-only",hardware=True))
    batches = []
    for variant in apps:
        barrier = threading.Barrier(4)
        with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
            futures = [pool.submit(run,variant,index,"parallel",barrier) for index in range(4)]
            group = [future.result() for future in futures]
        rows.extend(group)
        overlap = min(row["finished_ns"] for row in group)-max(row["started_ns"] for row in group)
        batches.append({"variant":variant,"processes":4,"invocation_overlap_ns":max(0,overlap),
                        "all_decoded":all(row["status"]=="decoded" for row in group)})
    report = {"schema":1,"scope":"dynamic-synthetic-process-decode-test-only","release_ready":False,
              "profile":{"width":PROFILE[0],"height":PROFILE[1],"frames":PROFILE[2],"source_fps":10},
              "results":rows,"parallel_batches":batches,
              "limitations":["12 seconds of content, decoded as fast as possible, not paced playback.",
                             "Four independent processes, not four sessions inside the app.",
                             "Invocation overlap includes registry startup and validation; not proof of simultaneous hardware decode.",
                             "CPU/RSS includes pixel verification; no GPU utilization or real SPICE claim."]}
    (root/"sequence-decode-evidence.json").write_text(json.dumps(report,indent=2,sort_keys=True)+"\n")
    print("MRV_SEQUENCE_DECODE_EVIDENCE "+json.dumps(report,sort_keys=True),flush=True)
    if any(row["status"]!="decoded" for row in rows if row["batch"]!="hardware-only"):
        raise ValueError("required sequence decode failed")
    if any(not b["all_decoded"] or b["invocation_overlap_ns"]<=0 for b in batches):
        raise ValueError("parallel process validation failed")

if __name__ == "__main__":
    main()
