"""Test-specific high-resolution gate; never rewrite raw test outcomes."""
import re

def known_edge_failure(row, width, height):
    if row.get("status") != "decode-failed" or row.get("exit_code") != 4 or row.get("pipeline_errors") != []:
        return False
    diagnostics = row.get("diagnostics", [])
    first = [re.fullmatch(r"MRV_DECODE_DIAG first_pixel frame=0 x=(\d+) y=0 rgb=(\d+),(\d+),(\d+) expected=red stride=(\d+)", d)
             for d in diagnostics]
    first = [m for m in first if m]
    if len(first) != 1:
        return False
    x, r, g, b, stride = map(int, first[0].groups())
    return (x == width//2-1 and 120 <= r <= 195 and 120 <= b <= 195 and g <= 70
            and stride >= width*3
            and diagnostics.count(f"MRV_DECODE_DIAG pixel_counts mismatches={height} near_boundary={height} total={width*height}") == 1
            and any(d == "MRV_DECODE_DIAG failure stage=pixel frames_validated=0 expected=30" for d in diagnostics)
            and any(d.startswith("MRV_DECODE_DIAG caps_decoder=video/x-raw, format=(string)NV12,") for d in diagnostics))

def complete(row, width, height, frames):
    metrics = row.get("metrics") or {}
    return (row.get("status") == "decoded" and row.get("exit_code") == 0
            and row.get("pipeline_errors") == [] and
            [metrics.get(k) for k in ("width", "height", "frames", "validated_pixels")]
            == [width, height, frames, width*height*frames])

def evaluate(rows, defaults, nv12, edges, solids, profiles, cases, codec_table):
    def key(row):
        return tuple(row[k] for k in ("profile", "codec", "variant", "decoder"))
    def indexed(items):
        index = {}
        for row in items:
            k = key(row)
            if k in index:
                raise ValueError("duplicate high-resolution evidence")
            index[k] = row
        return index
    main, default, raw, edge, solid = map(indexed, (rows, defaults, nv12, edges, solids))
    wanted = set()
    vt = set()
    for profile, codec in cases:
        wanted.add((profile, codec, "baseline", codec_table[codec][4]))
        candidate = (profile, codec, "no-libav", codec_table[codec][5])
        wanted.add(candidate)
        if codec in ("h264", "h265"):
            vt.add(candidate)
            hw = (profile, codec, "no-libav", "vtdec_hw")
            wanted.add(hw)
            vt.add(hw)
    if set(main) != wanted or set(default) != vt or set(raw) != vt or set(edge) != vt:
        raise ValueError("incomplete high-resolution evidence coverage")
    expected_solids = {k for k in vt if main[k]["status"] != "decoded" or default[k]["status"] != "decoded"}
    if set(solid) != expected_solids:
        raise ValueError("incomplete solid diagnostic coverage")
    results = []
    for k in sorted(wanted):
        profile, codec, variant, decoder = k
        w, h, n = profiles[profile]
        strict = main[k]
        baseline_key = (profile, codec, "baseline", codec_table[codec][4])
        same_fixture = strict["fixture_sha256"] == main[baseline_key]["fixture_sha256"]
        passed = same_fixture and complete(strict, w, h, n)
        status = "strict-rgb-passed" if passed else "failed"
        if k in vt:
            d, v, e = default[k], raw[k], edge[k]
            bound = all(x["fixture_sha256"] == strict["fixture_sha256"] for x in (d, v, e))
            strict_ok = complete(strict, w, h, n) or known_edge_failure(strict, w, h)
            default_ok = complete(d, w, h, n) or known_edge_failure(d, w, h)
            full = (complete(v, w, h, n) and v.get("nv12_samples") == n*w*h*3//2 and
                    v.get("reference_rgb_pixels") == n*w*h and complete(e, w, h, n))
            count = e.get("blended_pixels")
            full = full and type(count) is int and 0 <= count <= n*h
            if not complete(d, w, h, n):
                full = full and count == n*h
            control_ok = k not in solid or (solid[k].get("pattern") == "solid" and
                         solid[k]["fixture_sha256"] != strict["fixture_sha256"] and complete(solid[k], w, h, n))
            passed = same_fixture and bound and strict_ok and default_ok and full and control_ok
            status = ("independent-oracles-passed-known-edge" if passed and
                      (not complete(strict, w, h, n) or not complete(d, w, h, n))
                      else "independent-oracles-passed" if passed else "failed")
        results.append({"profile": profile, "codec": codec, "variant": variant, "decoder": decoder,
                        "status": status, "required": decoder != "vtdec_hw"})
    return results
