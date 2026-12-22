#!/usr/bin/env python3
"""Real libspice-server ticket authentication, reconnect and TLS-only main channel."""
import argparse
from contextlib import ExitStack
import importlib.util
import os
import re
import shlex
import socket
import select
import signal
import threading
import subprocess
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SPEC = importlib.util.spec_from_file_location("tls_fixture", HERE / "test-loopback-tls.py")
tls = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(tls)


def compile_fixture(destination, stress=False):
    flags = shlex.split(subprocess.check_output(
        ["pkg-config", "--cflags", "--libs", "spice-server", "glib-2.0"], text=True))
    defines = ["-DMRV_4K_STRESS_FIXTURE=1"] if stress else []
    subprocess.run(["xcrun", "clang", "-std=c11", *defines, str(HERE / "spice-auth-fixture.c"),
                    "-o", str(destination), *flags], check=True, timeout=60)


def test_case(app, root, fixture, name, server_ticket, success, display=False, partial=False,
              agent=None, require_credential_wipe=False):
    resize_case = agent in ("monitor-resize-full", "monitor-resize-1280-full")
    resize_1280 = agent == "monitor-resize-1280-full"
    target_w, target_h = (1280, 800) if resize_1280 else (1024, 768)
    target_size = f"{target_w}x{target_h}"
    with socket.socket() as reserved:
        reserved.bind(("127.0.0.1", 0))
        port = reserved.getsockname()[1]
    # Bind on loopback only. A port collision is an explicit fixture failure.
    profile = root / f"{name}.vv"
    profile.write_text(tls.fixture_profile(port, root / "trusted.pem", tls.SUBJECT))
    log = root / f"{name}.log"
    with log.open("wb") as output:
        command = [str(fixture), str(port), str(root / "trusted.pem"),
                   str(root / "server.pem"), str(root / "server.key"), server_ticket]
        if agent is not None:
            command.append("agent-" + agent)
        elif display:
            command.append("partial" if partial else "display")
        server = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if server.poll() is not None:
                    raise RuntimeError(f"{name}: fixture exited before test")
                if "READY" in log.read_text(errors="replace").splitlines():
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError(f"{name}: fixture not ready")
            env = {k: v for k, v in os.environ.items() if not k.startswith(("DYLD_", "GST_", "OPENSSL_"))}
            for key in list(env):
                if key.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy", "spice_proxy"):
                    env.pop(key)
            env["NO_PROXY"] = "127.0.0.1"
            env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
            env["GST_REGISTRY"] = str(root / "gst-registry.bin")
            env["MRV_ENABLE_INTEGRATION_PROBES"] = "1"
            env.pop("MRV_CANVAS_UPLOAD_FAULT", None)
            env.pop("MRV_CANVAS_BUDGET_FAULT", None)
            if display and not partial:
                env["MRV_CANVAS_BUDGET_FAULT"] = "1"
            if partial:
                env["MRV_CANVAS_UPLOAD_FAULT"] = "1"
            if require_credential_wipe:
                env["MRV_RECEIVE_TEST_TRACE"] = "1"
            exe = app / "Contents" / "MacOS" / "Mac Remote Viewer"
            mode = ("--loopback-spice-partial-probe" if partial else
                    "--loopback-spice-display-probe" if display else "--loopback-spice-auth-probe")
            client = [str(exe), mode, str(profile)]
            if agent in ("clipboard-full", "clipboard-invalid-full", "clipboard-bulk-full"):
                mode = {"clipboard-invalid-full": "--loopback-spice-clipboard-invalid-probe",
                        "clipboard-bulk-full": "--loopback-spice-clipboard-bulk-probe"}.get(agent, "--loopback-spice-clipboard-probe")
                client = [str(exe), mode, str(profile)]
            elif agent is not None:
                client = [str(exe), "--loopback-spice-agent-probe", str(profile), agent]
            result = subprocess.run(client, cwd=root, env=env, capture_output=True, text=True, timeout=100 if agent == "monitor-stress-full" else 50 if agent == "clipboard-bulk-full" else 45)
            lines = result.stdout.splitlines()
            expected = ("MRV_SPICE_PARTIAL_OK" if partial else "MRV_SPICE_DISPLAY_OK" if display else
                        ("MRV_SPICE_AUTH_OK" if success else "MRV_SPICE_AUTH_REJECTED"))
            if agent is not None:
                expected = "MRV_SPICE_CLIPBOARD_OK" if agent in ("clipboard-full", "clipboard-invalid-full", "clipboard-bulk-full") else "MRV_SPICE_AGENT_OK"
            if result.returncode != 0 or expected not in lines:
                print(result.stdout[-6000:])
                print(result.stderr[-6000:])
                raise AssertionError(f"{name}: missing expected auth result")
            if display and not partial:
                if lines.count("MRV_CANVAS_BUDGET_RECOVERY_OK") != 2:
                    raise AssertionError(f"{name}: missing allocation recovery in both connection rounds")
                print("MRV_CANVAS_BUDGET_RECOVERY_OK rounds=2", flush=True)
                for marker in ("MRV_METAL_DRAW_FAILURE_RECOVERY_OK",
                               "MRV_METAL_PRESENTATION_BACKPRESSURE_OK limit=1 blocked=128"):
                    if lines.count(marker) != 1:
                        raise AssertionError(f"{name}: missing or repeated {marker}")
                    print(marker, flush=True)
            if partial:
                if lines.count("MRV_CANVAS_UPLOAD_RECOVERY_OK") != 2:
                    raise AssertionError(f"{name}: missing full-upload recovery in both connection rounds")
                print("MRV_CANVAS_UPLOAD_RECOVERY_OK rounds=2", flush=True)
            if require_credential_wipe:
                markers = result.stderr.splitlines()
                required = ("MRV_NATIVE_AUTH_TICKET_WIPED", "MRV_NATIVE_SESSION_SECRET_WIPED",
                            "MRV_NATIVE_PROXY_SECRET_WIPED", "MRV_NATIVE_PROXY_URI_COPY_WIPED")
                if any(marker not in markers for marker in required):
                    raise AssertionError(f"{name}: missing candidate credential wipe evidence")
                if any(secret in result.stdout or secret in result.stderr for secret in
                       (tls.TICKET, "synthetic-password", "synthetic-user",
                        "synthetic-disposable-destination")):
                    raise AssertionError(f"{name}: synthetic credential appeared in output")
                print(f"MRV_NATIVE_CREDENTIAL_WIPE_OK {name}", flush=True)
            if agent in ("clipboard-full", "clipboard-invalid-full", "clipboard-bulk-full"):
                markers = ["MRV_CLIP_HOST_READY", "MRV_CLIP_GUEST_UTF8_OK"]
                if agent == "clipboard-invalid-full":
                    markers.append("MRV_CLIP_INVALID_RECOVERY_OK")
                if agent == "clipboard-bulk-full":
                    markers.extend(["MRV_CLIP_BULK_BOUNDARY_OK bytes=16777216", "MRV_CLIP_BULK_RECOVERY_OK"])
                markers.append("MRV_SPICE_CLIPBOARD_OK")
                actual = [line for line in lines if line.startswith(("MRV_CLIP_", "MRV_SPICE_CLIPBOARD_OK"))]
                if actual != markers:
                    raise AssertionError(f"{name}: incomplete clipboard lifecycle {actual}")
                print("\n".join(actual))
            elif agent == "monitor-stress-full":
                expected_stress = [f"MRV_RESIZE_STRESS_STAGE_OK stage={i} size={size}"
                                   for i, size in enumerate(("640x480", "3840x2160", "640x480", "3840x2160", "640x480"))]
                actual_stress = [line for line in lines if line.startswith("MRV_RESIZE_STRESS_STAGE_OK ")]
                if actual_stress != expected_stress or lines.count("MRV_RESIZE_STRESS_GRAPHICS_FINAL bytes=0") != 1:
                    raise AssertionError(f"{name}: incomplete resolution/ownership stress")
                print("\n".join(actual_stress), flush=True)
                print("MRV_RESIZE_STRESS_GRAPHICS_FINAL bytes=0", flush=True)
            elif agent is not None:
                capability = int(agent.endswith("full"))
                markers = [f"MRV_AGENT_CAPS_OK monitors={capability} clipboard={capability}",
                           "MRV_AGENT_REMOVED_OK main=connected", "MRV_SPICE_AGENT_OK"]
                actual = [line for line in lines if line.startswith(("MRV_AGENT_CAPS_OK ", "MRV_AGENT_REMOVED_OK ", "MRV_SPICE_AGENT_OK"))]
                if actual != markers:
                    raise AssertionError(f"{name}: unexpected agent lifecycle {actual}")
                print("\n".join(actual))
                if agent.startswith("monitor-"):
                    expected_monitor = [f"MRV_AGENT_MONITOR_TARGET {target_size}"]
                    if resize_1280:
                        expected_monitor.extend(["MRV_AGENT_MONITOR_SUBMISSION_QUEUED", "MRV_AGENT_MONITOR_REPORT_APPLIED"])
                    if capability and not resize_case:
                        expected_monitor.append("MRV_AGENT_MONITOR_UNAPPLIED_OK")
                    expected_monitor.append("MRV_AGENT_MONITOR_OFFLINE_OK")
                    actual_monitor = [line for line in lines if line.startswith("MRV_AGENT_MONITOR_")]
                    if actual_monitor != expected_monitor:
                        raise AssertionError(f"{name}: incorrect monitor request lifecycle: {actual_monitor}")
                    print("\n".join(actual_monitor))
                    if resize_case:
                        resize_markers = [line for line in lines if line.startswith("MRV_AGENT_RESIZE_")]
                        if resize_markers != ["MRV_AGENT_RESIZE_INITIAL_OK 640x480",
                                              f"MRV_AGENT_RESIZE_APPLIED_OK {target_size} pixels=cyan,magenta mapping=ok"]:
                            raise AssertionError(f"{name}: incomplete actual surface resize: {resize_markers}")
                        print("\n".join(resize_markers))
            elif partial:
                rounds = [line for line in lines if line.startswith("MRV_SPICE_PARTIAL_ROUND_OK ")]
                if rounds != [f"MRV_SPICE_PARTIAL_ROUND_OK {i} 640x480 center=red,green exterior=blue,blue,blue,blue" for i in (1, 2)]:
                    raise AssertionError("missing same-frame partial update results")
                if any(line.startswith("MRV_PARTIAL_MISMATCH") for line in lines):
                    raise AssertionError("partial update changed an exterior pixel")
                for line in rounds:
                    print(line)
            elif display:
                rounds = [line for line in lines if line.startswith("MRV_SPICE_DISPLAY_ROUND_OK ")]
                if len(rounds) != 2 or any(not line.startswith(f"MRV_SPICE_DISPLAY_ROUND_OK {i} 640x480 first-frame-ms=")
                                           or not line.endswith(" pixels=red,green")
                                           for i, line in enumerate(rounds, 1)):
                    raise AssertionError("did not complete both actual display rounds")
                for line in rounds:
                    print(line)
            if not display and agent is None:
                if lines.count("MRV_NATIVE_PROXY_CLEANUP_OK") != 1:
                    raise AssertionError("native offline proxy cleanup not verified")
                if lines.count("MRV_NATIVE_AUTH_CLEANUP_OK") != (3 if success else 1):
                    raise AssertionError("native terminal auth cleanup not verified")
                print("MRV_NATIVE_CREDENTIAL_CLEANUP_OK", name)
            if success and not display and agent is None and [line for line in lines if line.startswith("MRV_SPICE_AUTH_ROUND_OK ")] != [
                    f"MRV_SPICE_AUTH_ROUND_OK {i}" for i in range(1, 4)]:
                raise AssertionError("did not complete all three reconnect rounds")
        finally:
            if server.poll() is None:
                server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
            # Always emit bounded fixture logs, including on client assertion/timeout.
            print(f"{name}: fixture exit={server.returncode}")
            print(log.read_text(errors="replace")[-6000:])
        lines = log.read_text(errors="replace").splitlines()
        if server.returncode != 0:
            raise AssertionError(f"{name}: fixture exited abnormally")
        sizes = [re.fullmatch(r"FIXTURE_QXL_BYTES (\d+)", line)
                 for line in lines if line.startswith("FIXTURE_QXL_BYTES ")]
        if len(sizes) != 1 or sizes[0] is None:
            raise AssertionError(f"{name}: missing QXL memslot size")
        qxl_bytes = int(sizes[0].group(1))
        if agent == "monitor-stress-full":
            if qxl_bytes < 3 * 3840 * 2160 * 4:
                raise AssertionError("4K fixture: wrong memslot variant")
        elif not 0 < qxl_bytes < 16 * 1024 * 1024:
            raise AssertionError("standard fixture: unexpected large memslot")
        initialized = [line for line in lines if line.startswith("MAIN_INITIALIZED ")]
        if display:
            display_channels = [line for line in lines if line.startswith("DISPLAY_INITIALIZED ")]
            if (display_channels != ["DISPLAY_INITIALIZED tls=1"] * 2
                    or "PRIMARY_CREATED 640x480" not in lines or "VM_STARTED" not in lines):
                raise AssertionError(f"unexpected display channels or lifecycle: {display_channels}")
            counts = [re.fullmatch(r"DRAW_COUNTS submitted=(\d+) consumed=(\d+) released=(\d+)", line)
                      for line in lines if line.startswith("DRAW_COUNTS ")]
            if len(counts) != 1 or counts[0] is None:
                raise AssertionError("missing QXL worker counters")
            submitted, consumed, released = map(int, counts[0].groups())
            if not 0 < consumed <= submitted or not 0 <= released <= consumed:
                raise AssertionError(f"invalid QXL worker counters: {submitted}/{consumed}/{released}")
        if partial:
            patches = [re.fullmatch(r"PARTIAL_COUNTS submitted=(\d+) rect=240,180,160,120", line)
                       for line in lines if line.startswith("PARTIAL_COUNTS ")]
            if len(patches) != 1 or patches[0] is None or int(patches[0].group(1)) < 4:
                raise AssertionError("missing actual partial QXL draw commands")
        if agent == "monitor-stress-full":
            expected_surfaces = [f"STRESS_PRIMARY stage={i} {size}" for i, size in enumerate(
                ("3840x2160", "640x480", "3840x2160", "640x480"), 1)]
            actual_surfaces = [line for line in lines if line.startswith("STRESS_PRIMARY ")]
            if actual_surfaces != expected_surfaces or lines.count("DISPLAY_INITIALIZED tls=1") != 1:
                raise AssertionError(f"{name}: missing actual server surface transitions")
            if not all(lines.count(marker) == 1 for marker in (
                "AGENT_CLIENT_CAPS", "AGENT_CAPS_SENT monitors=1 clipboard=1", "AGENT_CAPS_DELIVERED")):
                raise AssertionError(f"{name}: missing real agent negotiation")
            counts = [re.fullmatch(r"DRAW_COUNTS submitted=(\d+) consumed=(\d+) released=(\d+)", line)
                      for line in lines if line.startswith("DRAW_COUNTS ")]
            if len(counts) != 1 or counts[0] is None:
                raise AssertionError(f"{name}: missing QXL lifecycle")
            submitted, consumed, released = map(int, counts[0].groups())
            if not 0 < consumed <= submitted or not 0 <= released <= consumed:
                raise AssertionError(f"{name}: invalid QXL lifecycle")
        elif agent is not None:
            capability = int(agent.endswith("full"))
            required = ["AGENT_CLIENT_CAPS", f"AGENT_CAPS_SENT monitors={capability} clipboard={capability}",
                        "AGENT_CAPS_DELIVERED", "AGENT_REMOVED", "AGENT_RESULT received=1 delivered=1 removed=1 error=0"]
            if any(lines.count(marker) != 1 for marker in required):
                raise AssertionError(f"{name}: incomplete synthetic guest-agent exchange")
            if agent in ("clipboard-full", "clipboard-invalid-full", "clipboard-bulk-full"):
                clip_markers = ["AGENT_CLIP_HOST_GRAB", "AGENT_CLIP_HOST_REQUEST", "AGENT_CLIP_HOST_UTF8_OK",
                                "AGENT_CLIP_GUEST_GRAB", "AGENT_CLIP_GUEST_REQUEST", "AGENT_CLIP_GUEST_UTF8_SENT"]
                if agent == "clipboard-invalid-full":
                    for stage in range(1, 4):
                        clip_markers.extend([f"AGENT_CLIP_INVALID_GRAB stage={stage}", f"AGENT_CLIP_INVALID_SENT stage={stage}"])
                clip_markers.append("AGENT_CLIP_RESULT host=1 guest-request=1 guest-sent=1")
                if agent == "clipboard-invalid-full":
                    clip_markers.append("AGENT_CLIP_INVALID_RESULT requests=3 sent=3")
                actual_clip = [line for line in lines if line.startswith("AGENT_CLIP_")]
                if agent == "clipboard-bulk-full":
                    bulk_markers = [line for line in actual_clip if line.startswith("AGENT_CLIP_BULK_")]
                    queued = [line for line in bulk_markers if line.startswith("AGENT_CLIP_BULK_QUEUED ")]
                    if len(queued) != 2 or any(not re.fullmatch(
                        rf"AGENT_CLIP_BULK_QUEUED stage={stage} bytes={16777216 + stage - 1} chunks=\d+", line)
                        for stage, line in enumerate(queued, 1)):
                        raise AssertionError("missing bounded bulk messages")
                    if [line for line in bulk_markers if line.startswith("AGENT_CLIP_BULK_DRAINED ")] != [
                            "AGENT_CLIP_BULK_DRAINED stage=1", "AGENT_CLIP_BULK_DRAINED stage=2"]:
                        raise AssertionError("bulk messages not fully drained")
                    if bulk_markers.count("AGENT_CLIP_BULK_RESULT requests=3 sent=3 drained=2") != 1:
                        raise AssertionError("bulk clipboard transfer did not finish")
                    actual_clip = [line for line in actual_clip if not line.startswith("AGENT_CLIP_BULK_")]
                    clip_markers = clip_markers[:-1] + [marker for stage in range(1, 4)
                        for marker in (f"AGENT_CLIP_INVALID_GRAB stage={stage}", f"AGENT_CLIP_INVALID_SENT stage={stage}")] + clip_markers[-1:]
                if actual_clip != clip_markers:
                    raise AssertionError(f"{name}: incomplete wire clipboard exchange {actual_clip}")
            if agent.startswith("monitor-"):
                if [line for line in lines if line.startswith("DISPLAY_INITIALIZED ")] != ["DISPLAY_INITIALIZED tls=1"]:
                    raise AssertionError(f"{name}: expected one TLS display channel")
                summaries = [re.fullmatch(r"AGENT_MONITOR_RESULT requests=(\d+) targets=(\d+)", line)
                             for line in lines if line.startswith("AGENT_MONITOR_RESULT ")]
                if len(summaries) != 1 or summaries[0] is None:
                    raise AssertionError(f"{name}: missing actual monitor wire counts")
                requests, targets = map(int, summaries[0].groups())
                target_marker = f"AGENT_MONITOR_REQUEST width={target_w} height={target_h}"
                target_lines = lines.count(target_marker)
                if capability:
                    if not 1 <= targets <= requests or target_lines < targets:
                        raise AssertionError(f"{name}: no matching monitor configuration on wire")
                elif targets or target_lines:
                    raise AssertionError(f"{name}: sent target to limited agent")
                counts = [re.fullmatch(r"DRAW_COUNTS submitted=(\d+) consumed=(\d+) released=(\d+)", line)
                          for line in lines if line.startswith("DRAW_COUNTS ")]
                if len(counts) != 1 or counts[0] is None:
                    raise AssertionError(f"{name}: missing display lifecycle counts")
                submitted, consumed, released = map(int, counts[0].groups())
                if not 0 < consumed <= submitted or not 0 <= released <= consumed:
                    raise AssertionError(f"{name}: invalid draw lifecycle")
                if resize_case:
                    primary_marker = f"AGENT_PRIMARY_RESIZED {target_size}"
                    if lines.count(primary_marker) != 1:
                        raise AssertionError(f"{name}: missing server primary surface resize")
                    # The client-side phase marker checks that the attempt count
                    # stays fixed after it observes the matching display. A wire
                    # request already in flight before the report may arrive
                    # after the server's local primary-surface marker.
                print(f"METRIC {name} wire-requests={requests} matching-targets={targets}")
        if success and initialized != ["MAIN_INITIALIZED tls=1"] * (1 if agent is not None else 2 if display else 3):
            raise AssertionError(f"{name}: unexpected TLS main-channel initializations: {initialized}")
        if not success and initialized:
            raise AssertionError(f"{name}: rejected ticket initialized a channel")
        print(f"{name}: authenticated TLS main channels={len(initialized)}")


def compile_native_probe(app, destination, source="spice-native-multi.c"):
    frameworks = app / "Contents" / "Frameworks"
    names = ("libspice-client-glib-2.0.8.dylib", "libgio-2.0.0.dylib",
             "libgobject-2.0.0.dylib", "libglib-2.0.0.dylib")
    libraries = [frameworks / name for name in names]
    if not all(path.is_file() for path in libraries):
        raise RuntimeError("native probe: packaged dylibs missing")
    flags = shlex.split(subprocess.check_output(
        ["pkg-config", "--cflags", "spice-client-glib-2.0"], text=True))
    subprocess.run(["xcrun", "clang", "-std=c11", *flags,
                    str(HERE / source), "-o", str(destination),
                    *map(str, libraries), "-Wl,-rpath," + str(frameworks)],
                   check=True, timeout=60)
    # Check linkage before executing: probe must not link host copies.
    linked = subprocess.check_output(["/usr/bin/otool", "-L", str(destination)], text=True)
    print(linked)
    if "/opt/homebrew/" in linked or "/usr/local/" in linked:
        raise RuntimeError("native probe: unexpected host dylib dependency")
    for name in names:
        if "@rpath/" + name not in linked:
            raise RuntimeError(f"native probe: missing packaged dependency {name}")


def validate_multi_metrics(lines, network_fault=False, relay_stall=False):
    """Require one sustained, measurable window per phase; no CI speed threshold."""
    expected = {(0, 4): set(range(4))} if network_fault else {(i, 4): set(range(4)) for i in range(4)}
    if relay_stall:
        expected = {(0, 4): set(range(4)), (1, 4): set(range(4))}
    expected[(2, 3)] = {0, 2, 3}
    resources = {}
    samples = {}
    gpu = {}
    for line in lines:
        if line.startswith("MRV_MULTI_RESOURCES "):
            match = re.fullmatch(
                r"MRV_MULTI_RESOURCES active=(\d+) live=(\d+) elapsed-ms=(\d+) cpu-ms=(\d+) peak-rss-bytes=(\d+)", line)
            if not match:
                raise AssertionError("malformed resource metrics")
            active, live, elapsed, cpu, rss = map(int, match.groups())
            key = (active, live)
            if key not in expected or key in resources or elapsed < 3000 or rss <= 0:
                raise AssertionError(f"invalid resource metrics: {line}")
            resources[key] = elapsed
            print(f"METRIC phase={active}/{live} process-cpu-percent={100 * cpu / elapsed:.1f} peak-rss-MiB={rss / 1048576:.2f}")
        elif line.startswith("MRV_MULTI_SAMPLES "):
            match = re.fullmatch(
                r"MRV_MULTI_SAMPLES active=(\d+) live=(\d+) session=(\d+) count=(\d+) elapsed-ms=(\d+)", line)
            if not match:
                raise AssertionError("malformed sample metrics")
            active, live, session, count, elapsed = map(int, match.groups())
            key = (active, live)
            if (key not in expected or session not in expected[key] or
                    (key, session) in samples or count <= 0 or elapsed < 3000):
                raise AssertionError(f"invalid sample metrics: {line}")
            samples[(key, session)] = (elapsed, count)
            print(f"METRIC phase={active}/{live} session={session} gpu-readback-completions-per-second={1000 * count / elapsed:.2f}")
        elif line.startswith("MRV_MULTI_GPU "):
            match = re.fullmatch(
                r"MRV_MULTI_GPU active=(\d+) live=(\d+) session=(\d+) valid=(\d+) unavailable=(\d+) total-ns=(\d+) max-ns=(\d+)", line)
            if not match:
                raise AssertionError("malformed GPU metrics")
            active, live, session, valid, unavailable, total, maximum = map(int, match.groups())
            key = ((active, live), session)
            if key in gpu or valid + unavailable <= 0:
                raise AssertionError(f"invalid GPU metrics: {line}")
            if valid:
                if not 0 < maximum <= total <= valid * maximum + valid:
                    raise AssertionError(f"inconsistent GPU durations: {line}")
                print(f"METRIC phase={active}/{live} session={session} gpu-command-mean-ms={total / valid / 1e6:.3f} gpu-command-max-ms={maximum / 1e6:.3f} valid={valid} unavailable={unavailable}")
            else:
                if total or maximum:
                    raise AssertionError(f"duration without timestamps: {line}")
                print(f"METRIC phase={active}/{live} session={session} gpu-command-timing=unavailable samples={unavailable}")
            gpu[key] = valid + unavailable
    if set(resources) != set(expected) or set(samples) != {
            (key, session) for key, sessions in expected.items() for session in sessions}:
        raise AssertionError("incomplete multi-session metrics")
    if any(elapsed != resources[key] for (key, _), (elapsed, _) in samples.items()):
        raise AssertionError("inconsistent phase measurement window")
    if gpu != {key: count for key, (_, count) in samples.items()}:
        raise AssertionError("missing or inconsistent GPU timestamp sample counts")


def validate_workspace_soak(lines):
    samples = []
    pattern = re.compile(
        r"MRV_WORKSPACE_SOAK phase=(\d+) elapsed-ms=(\d+) rss-bytes=(\d+) "
        r"peak-rss-bytes=(\d+) cpu-ms=(\d+) live=(\d+)")
    for line in lines:
        if not line.startswith("MRV_WORKSPACE_SOAK "):
            continue
        match = pattern.fullmatch(line)
        if not match:
            raise AssertionError("malformed workspace soak measurement")
        phase, elapsed, rss, peak, cpu, live = map(int, match.groups())
        if phase != len(samples) or phase > 7 or rss <= 0 or peak <= 0:
            raise AssertionError(f"invalid workspace soak sample: {line}")
        if live != (0 if phase == 7 else 4):
            raise AssertionError(f"workspace soak session count: {line}")
        if phase and (elapsed <= samples[-1][0] or cpu < samples[-1][3] or peak < samples[-1][2]):
            raise AssertionError("non-monotonic elapsed/CPU/peak RSS")
        if 1 <= phase <= 6 and elapsed < phase * 20000:
            raise AssertionError("workspace soak interval too short")
        samples.append((elapsed, rss, peak, cpu))
    if len(samples) != 8:
        raise AssertionError("missing workspace soak/cleanup measurements")
    start, end, closed = samples[0], samples[6], samples[7]
    if end[0] - start[0] < 119900:
        raise AssertionError("workspace soak did not sustain four sessions for 120 seconds")
    print(f"METRIC workspace-soak duration-ms={end[0]-start[0]} "
          f"rss-start-MiB={start[1]/1048576:.2f} rss-end-MiB={end[1]/1048576:.2f} "
          f"rss-max-sampled-MiB={max(s[1] for s in samples[:7])/1048576:.2f} "
          f"rss-delta-MiB={(end[1]-start[1])/1048576:.2f} "
          f"rss-after-close-MiB={closed[1]/1048576:.2f} "
          f"cpu-percent={100*(end[3]-start[3])/(end[0]-start[0]):.2f}")


def validate_workspace_churn(lines):
    """Check actual reconnect cycles; weak-reference counts are diagnostic."""
    samples = []
    weak = []
    batches = {}
    unhost = []
    metric = re.compile(
        r"MRV_WORKSPACE_CHURN phase=(\d+) elapsed-ms=(\d+) rss-bytes=(\d+) "
        r"peak-rss-bytes=(\d+) cpu-ms=(\d+) live=(\d+)")
    weak_pattern = re.compile(r"MRV_WORKSPACE_WEAK round=(\d+) controllers=(\d+) canvases=(\d+)")
    batch_pattern = re.compile(r"MRV_WORKSPACE_WEAK_BATCH sample=(\d+) batch=(\d+) controllers=(\d+) canvases=(\d+)")
    unhost_pattern = re.compile(r"MRV_WORKSPACE_WEAK_UNHOST before=(\d+) controllers=(\d+) canvases=(\d+)")
    for line in lines:
        if line.startswith("MRV_WORKSPACE_WEAK_BATCH "):
            m = batch_pattern.fullmatch(line)
            if not m:
                raise AssertionError("invalid weak batch diagnostic")
            sample, batch, controllers, canvases = map(int, m.groups())
            if not 0 <= batch <= sample <= 5 or max(controllers, canvases) > 4 or (sample, batch) in batches:
                raise AssertionError(f"invalid weak batch: {line}")
            batches[(sample, batch)] = (controllers, canvases)
        elif line.startswith("MRV_WORKSPACE_WEAK_UNHOST "):
            m = unhost_pattern.fullmatch(line)
            if not m:
                raise AssertionError("invalid host teardown diagnostic")
            unhost.append(tuple(map(int, m.groups())))
        elif line.startswith("MRV_WORKSPACE_CHURN "):
            m = metric.fullmatch(line)
            if not m:
                raise AssertionError("invalid churn resource sample")
            phase, elapsed, rss, peak, cpu, live = map(int, m.groups())
            if phase != len(samples) or phase > 5 or not rss or not peak or live:
                raise AssertionError(f"invalid churn phase: {line}")
            if samples and (elapsed <= samples[-1][0] or peak < samples[-1][2] or cpu < samples[-1][3]):
                raise AssertionError("non-monotonic churn resource samples")
            samples.append((elapsed, rss, peak, cpu))
        elif line.startswith("MRV_WORKSPACE_WEAK "):
            m = weak_pattern.fullmatch(line)
            if not m:
                raise AssertionError("invalid churn weak-reference sample")
            phase, controllers, canvases = map(int, m.groups())
            if phase != len(weak) or phase > 5 or max(controllers, canvases) > 4 * (phase + 1):
                raise AssertionError(f"invalid survivor count: {line}")
            weak.append((controllers, canvases))
    if len(samples) != 6 or len(weak) != 6:
        raise AssertionError("incomplete churn metrics")
    if set(batches) != {(sample, batch) for sample in range(6) for batch in range(sample + 1)}:
        raise AssertionError("missing per-batch weak references")
    for sample, (controllers, canvases) in enumerate(weak):
        if (controllers, canvases) != tuple(sum(batches[(sample, batch)][i] for batch in range(sample + 1))
                                          for i in range(2)):
            raise AssertionError("weak-reference totals disagree with batch counts")
    if len(unhost) != 1 or max(unhost[0]) > 24:
        raise AssertionError("missing or invalid final host teardown diagnostic")
    before, after, canvases = unhost[0]
    if after or canvases:
        raise AssertionError("workspace: retained controllers or canvases after unhost")
    print(f"METRIC workspace-unhost controllers-before={before} controllers-after={after} canvases-after={canvases}")
    expected = []
    for i in range(1, 6):
        expected.extend([f"MRV_WORKSPACE_CHURN_OPEN_OK round={i} live=4",
                         f"MRV_WORKSPACE_CHURN_CLOSE_OK round={i} live=0 views=0"])
    markers = [line for line in lines if line.startswith(("MRV_WORKSPACE_CHURN_OPEN_OK ", "MRV_WORKSPACE_CHURN_CLOSE_OK "))]
    if markers != expected or lines.count("MRV_WORKSPACE_CHURN_OK cycles=6 sessions=24") != 1:
        raise AssertionError("incomplete repeated workspace lifecycle")
    for i, ((elapsed, rss, peak, cpu), (controllers, canvases)) in enumerate(zip(samples, weak)):
        print(f"METRIC workspace-churn round={i} rss-MiB={rss/1048576:.2f} "
              f"rss-delta-MiB={(rss-samples[0][1])/1048576:.2f} "
              f"weak-controllers={controllers} weak-canvases={canvases}")


def validate_workspace_graphics(lines):
    """Track logical ownership independently of RSS and require final release."""
    pattern = re.compile(r"MRV_WORKSPACE_GRAPHICS kind=(soak|churn) phase=(\d+) bytes=(\d+) live=(\d+)")
    observed = {}
    for line in lines:
        if not line.startswith("MRV_WORKSPACE_GRAPHICS "):
            continue
        match = pattern.fullmatch(line)
        if not match:
            raise AssertionError("invalid workspace graphics measurement")
        kind, phase, used, live = match.groups()
        key = (kind, int(phase))
        used, live = int(used), int(live)
        if key in observed or used > 2 * 1024 * 1024 * 1024:
            raise AssertionError("duplicate or over-limit graphics sample")
        expected_live = 4 if kind == "soak" and key[1] < 7 else 0
        if live != expected_live or (live and used == 0):
            raise AssertionError("invalid graphics ownership during workspace lifecycle")
        observed[key] = used
    if set(observed) != ({("soak", i) for i in range(8)} | {("churn", i) for i in range(6)}):
        raise AssertionError("incomplete workspace graphics samples")
    final = [line for line in lines if line.startswith("MRV_WORKSPACE_GRAPHICS_FINAL ")]
    if final != ["MRV_WORKSPACE_GRAPHICS_FINAL bytes=0"]:
        raise AssertionError("owned graphics allocations remain after unhost")
    for (kind, phase), used in observed.items():
        print(f"METRIC workspace-graphics kind={kind} phase={phase} bytes={used}")
    print(final[0], flush=True)


def run_network_fault_client(command, root, env, victim):
    """Wait for an explicit live-display barrier before killing a test-owned peer."""
    stdout_path = root / "network-fault-client.out"
    stderr_path = root / "network-fault-client.err"
    with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
        client = subprocess.Popen(command, cwd=root, env=env, stdout=stdout, stderr=stderr)
        try:
            deadline = time.monotonic() + 25
            while time.monotonic() < deadline:
                if client.poll() is not None:
                    raise AssertionError("network fault: client exited before live barrier")
                if "MRV_NETWORK_FAULT_READY victim=1 live=4" in stdout_path.read_text(errors="replace").splitlines():
                    break
                time.sleep(0.05)
            else:
                raise AssertionError("network fault: missing live barrier")
            if victim.poll() is not None:
                raise AssertionError("network fault: victim exited before injection")
            # Real socket loss, not an app cancellation or a fabricated callback.
            victim.kill()
            if victim.wait(timeout=5) != -9:
                raise AssertionError("network fault: expected SIGKILL")
            print("MRV_NETWORK_FAULT_INJECTED victim=1 signal=9", flush=True)
            client.wait(timeout=35)
        finally:
            if client.poll() is None:
                client.kill()
                client.wait(timeout=5)
            print(stdout_path.read_text(errors="replace")[-12000:], flush=True)
            print(stderr_path.read_text(errors="replace")[-16000:], flush=True)
    return subprocess.CompletedProcess(command, client.returncode,
                                       stdout_path.read_text(errors="replace"),
                                       stderr_path.read_text(errors="replace"))


def test_ticket_expiry(app, root, fixture):
    """Expire a matching ticket, rotate the same server, explicitly reopen."""
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    old = root / "expiry-old.vv"
    fresh = root / "expiry-fresh.vv"
    old.write_text(tls.fixture_profile(port, root / "trusted.pem", tls.SUBJECT))
    log = root / "ticket-expiry-server.log"
    out = root / "ticket-expiry-client.out"
    err = root / "ticket-expiry-client.err"
    with log.open("wb") as output, out.open("wb") as stdout, err.open("wb") as stderr:
        server = subprocess.Popen([str(fixture), str(port), str(root / "trusted.pem"),
                                   str(root / "server.pem"), str(root / "server.key"),
                                   tls.TICKET, "ticket-expiry"], stdout=output, stderr=subprocess.STDOUT)
        client = None

        def wait_marker(path, marker, seconds):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                if server.poll() is not None or (client is not None and client.poll() is not None):
                    raise AssertionError("ticket expiry: premature process exit")
                if marker in path.read_text(errors="replace").splitlines():
                    return
                time.sleep(0.05)
            raise AssertionError(f"ticket expiry: missing {marker}")

        try:
            wait_marker(log, "READY", 10)
            if "TICKET_EXPIRY_ARMED ttl=2" not in log.read_text().splitlines():
                raise AssertionError("ticket expiry: fixture did not arm expiry")
            # Beyond actual expiry, including wall-clock granularity.
            time.sleep(4)
            env = {k: v for k, v in os.environ.items() if not k.startswith(("DYLD_", "GST_", "OPENSSL_"))}
            for key in list(env):
                if key.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy", "spice_proxy"):
                    env.pop(key)
            env.update(NO_PROXY="127.0.0.1", PATH="/usr/bin:/bin:/usr/sbin:/sbin",
                       GST_REGISTRY=str(root / "gst-registry.bin"), MRV_ENABLE_INTEGRATION_PROBES="1",
                       MRV_GLIB_TRACE="1")
            exe = app / "Contents" / "MacOS" / "Mac Remote Viewer"
            client = subprocess.Popen([str(exe), "--loopback-spice-ticket-expiry-probe", str(old), str(fresh)],
                                      cwd=root, env=env, stdout=stdout, stderr=stderr)
            wait_marker(out, "MRV_TICKET_EXPIRY_REJECTED", 15)
            wait_marker(out, "MRV_TICKET_EXPIRY_NO_RETRY seconds=3", 8)
            if "MAIN_INITIALIZED tls=1" in log.read_text().splitlines():
                raise AssertionError("ticket expiry: expired ticket authenticated")
            before = [line for line in err.read_text(errors="replace").splitlines()
                      if line.startswith("MRV_CONN_CONNECT session=")]
            if len(before) != 1:
                raise AssertionError("ticket expiry: unexpected automatic retry")
            server.send_signal(signal.SIGUSR1)
            wait_marker(log, "TICKET_ROTATED ok=1", 5)
            staging = root / "expiry-fresh.tmp"
            staging.write_text(tls.fixture_profile(port, root / "trusted.pem", tls.SUBJECT).replace(
                "password=" + tls.TICKET + "\n", "password=mrv-ci-fresh-ticket\n"))
            staging.replace(fresh)
            client.wait(timeout=20)
        finally:
            if client is not None and client.poll() is None:
                client.kill()
                client.wait(timeout=5)
            if server.poll() is None:
                server.terminate()
            try:
                server.wait(timeout=5)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
            for path in (out, err, log):
                contents = path.read_text(errors="replace")
                if any(ticket in contents for ticket in (tls.TICKET, "mrv-ci-fresh-ticket")):
                    raise AssertionError("ticket expiry: credential in diagnostic output")
                print(contents[-6000:], flush=True)
        markers = [line for line in out.read_text().splitlines() if line.startswith("MRV_TICKET_EXPIRY_")]
        if client.returncode or markers != ["MRV_TICKET_EXPIRY_REJECTED",
                "MRV_TICKET_EXPIRY_NO_RETRY seconds=3", "MRV_TICKET_EXPIRY_FRESH_OK",
                "MRV_TICKET_EXPIRY_OK"]:
            raise AssertionError("ticket expiry: incomplete client recovery")
        lines = log.read_text().splitlines()
        connects = [line for line in err.read_text().splitlines() if line.startswith("MRV_CONN_CONNECT session=")]
        if (server.returncode != 0 or len(connects) != 2 or
                lines.count("TICKET_ROTATED ok=1") != 1 or lines.count("MAIN_INITIALIZED tls=1") != 1 or
                lines.index("TICKET_ROTATED ok=1") >= lines.index("MAIN_INITIALIZED tls=1")):
            raise AssertionError("ticket expiry: unexpected connection or rotation evidence")


def test_handshake_stall(app, root, fixture):
    """Accept TCP and a TLS ClientHello, but never send a response or FIN."""
    log = root / "handshake-stall-healthy.log"
    with socket.socket() as silent, socket.socket() as reservation, log.open("wb") as output:
        silent.bind(("127.0.0.1", 0))
        silent.listen(4)
        silent.settimeout(12)
        reservation.bind(("127.0.0.1", 0))
        healthy_port = reservation.getsockname()[1]
        reservation.close()
        healthy = subprocess.Popen([
            str(fixture), str(healthy_port), str(root / "trusted.pem"),
            str(root / "server.pem"), str(root / "server.key"), tls.TICKET,
        ], stdout=output, stderr=subprocess.STDOUT)
        client = None
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if healthy.poll() is not None:
                    raise AssertionError("handshake stall: healthy fixture exited")
                if "READY" in log.read_text(errors="replace").splitlines():
                    break
                time.sleep(0.05)
            else:
                raise AssertionError("handshake stall: healthy fixture not ready")
            profiles = []
            for name, port in (("silent", silent.getsockname()[1]), ("healthy", healthy_port)):
                path = root / f"handshake-stall-{name}.vv"
                path.write_text(tls.fixture_profile(port, root / "trusted.pem", tls.SUBJECT))
                profiles.append(path)
            env = {k: v for k, v in os.environ.items() if not k.startswith(("DYLD_", "GST_", "OPENSSL_"))}
            for key in list(env):
                if key.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy", "spice_proxy"):
                    env.pop(key)
            env["NO_PROXY"] = "127.0.0.1"
            env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
            env["GST_REGISTRY"] = str(root / "gst-registry.bin")
            env["MRV_ENABLE_INTEGRATION_PROBES"] = "1"
            exe = app / "Contents" / "MacOS" / "Mac Remote Viewer"
            client = subprocess.Popen([str(exe), "--loopback-spice-handshake-stall-probe", *map(str, profiles)],
                                      cwd=root, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                      text=True)
            peer, address = silent.accept()
            with peer:
                peer.settimeout(4)
                first = peer.recv(1)
                if address[0] != "127.0.0.1" or first != b"\x16":
                    raise AssertionError("handshake stall: missing TLS record")
                # Keep the accepted socket open without replying until the
                # client's deadline and healthy reconnect have both elapsed.
                print("MRV_HANDSHAKE_STALL_TLS_SILENCE", flush=True)
                stdout, stderr = client.communicate(timeout=35)
                print(stdout[-6000:], flush=True)
                print(stderr[-6000:], flush=True)
                lines = stdout.splitlines()
                markers = [line for line in lines if line.startswith("MRV_HANDSHAKE_STALL_")]
                if client.returncode or len(markers) != 3:
                    raise AssertionError("handshake stall: failed timeout/reconnect")
                timing = re.fullmatch(r"MRV_HANDSHAKE_STALL_TIMEOUT_OK elapsed-ms=(\d+)", markers[0])
                if not timing or not 7500 <= int(timing.group(1)) < 12000 or markers[1:] != [
                        "MRV_HANDSHAKE_STALL_RECONNECT_OK stable-seconds=9", "MRV_HANDSHAKE_STALL_OK"]:
                    raise AssertionError("handshake stall: incorrect timeout or recovery markers")
                # Drain only bounded handshake bytes; require the client-side
                # close instead of closing the silent peer ourselves first.
                total = 1
                while total <= 65536:
                    chunk = peer.recv(4096)
                    if not chunk:
                        break
                    total += len(chunk)
                else:
                    raise AssertionError("handshake stall: excessive TLS data")
                print("MRV_HANDSHAKE_STALL_PEER_CLOSED", flush=True)
        finally:
            if client is not None and client.poll() is None:
                client.kill()
                client.communicate(timeout=5)
            if healthy.poll() is None:
                healthy.terminate()
            try:
                healthy.wait(timeout=5)
            except subprocess.TimeoutExpired:
                healthy.kill()
                healthy.wait(timeout=5)
            print(log.read_text(errors="replace")[-4000:], flush=True)
        lines = log.read_text(errors="replace").splitlines()
        if healthy.returncode != 0 or lines.count("MAIN_INITIALIZED tls=1") != 1:
            raise AssertionError("handshake stall: no authenticated healthy reconnect")


class PausableRelay:
    """Loopback-only opaque TCP forwarder, bounded buffers, no TLS termination."""
    LIMIT = 65536

    def __init__(self, target):
        self.target = target
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(8)
        self.listener.setblocking(False)
        self.port = self.listener.getsockname()[1]
        self.pause = threading.Event()
        self.paused = threading.Event()
        self.stop = threading.Event()
        self.error = None
        self.thread = threading.Thread(target=self.run, daemon=True)
        self.thread.start()

    def run(self):
        peers = {}
        pending = {}
        eof = set()

        def close_pair(sock):
            other = peers.pop(sock)
            peers.pop(other)
            for endpoint in (sock, other):
                pending.pop(endpoint, None)
                eof.discard(endpoint)
                endpoint.close()

        try:
            while not self.stop.is_set():
                if self.pause.is_set():
                    self.paused.set()
                    self.stop.wait(0.02)
                    continue
                self.paused.clear()
                readers = [self.listener] + [s for s in peers if s not in eof and len(pending[peers[s]]) < self.LIMIT]
                writers = [s for s in peers if pending[s]]
                readable, writable, _ = select.select(readers, writers, [], 0.02)
                if self.pause.is_set():
                    continue
                for s in readable:
                    if s is self.listener:
                        client, address = s.accept()
                        try:
                            if address[0] != "127.0.0.1" or len(peers) >= 16:
                                raise RuntimeError("relay: unexpected peer")
                            server = socket.create_connection(("127.0.0.1", self.target), timeout=2)
                        except BaseException:
                            client.close()
                            raise
                        for endpoint in (client, server):
                            endpoint.setblocking(False)
                            pending[endpoint] = bytearray()
                        peers[client], peers[server] = server, client
                    elif s in peers:
                        try:
                            data = s.recv(self.LIMIT - len(pending[peers[s]]))
                        except BlockingIOError:
                            continue
                        except (ConnectionResetError, BrokenPipeError):
                            close_pair(s)
                            continue
                        if data:
                            pending[peers[s]].extend(data)
                        else:
                            eof.add(s)
                for s in writable:
                    if s not in peers:
                        continue
                    try:
                        sent = s.send(pending[s])
                    except BlockingIOError:
                        continue
                    except (ConnectionResetError, BrokenPipeError):
                        close_pair(s)
                        continue
                    if not sent:
                        close_pair(s)
                    else:
                        del pending[s][:sent]
                # Once a read EOF's buffered data drains, forward FIN.
                for s in list(eof):
                    if s not in peers:
                        continue
                    other = peers[s]
                    if not pending[other]:
                        try:
                            other.shutdown(socket.SHUT_WR)
                        except OSError:
                            pass
                        if other in eof and not pending[s]:
                            close_pair(s)
        except Exception as exc:
            self.error = type(exc).__name__
        finally:
            for s in list(peers):
                s.close()
            self.listener.close()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=4)
        if self.thread.is_alive() or self.error:
            raise AssertionError(f"relay: worker failed ({self.error})")


def run_relay_stall_client(command, root, env, relay, victim):
    stdout_path = root / "relay-stall-client.out"
    stderr_path = root / "relay-stall-client.err"
    with stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
        client = subprocess.Popen(command, cwd=root, env=env, stdout=stdout, stderr=stderr)

        def wait_marker(marker, seconds):
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                if client.poll() is not None or victim.poll() is not None or relay.error:
                    raise AssertionError("relay stall: premature process exit")
                if marker in stdout_path.read_text(errors="replace").splitlines():
                    return
                time.sleep(0.025)
            raise AssertionError("relay stall: missing barrier")

        try:
            wait_marker("MRV_RELAY_STALL_READY victim=1 live=4", 25)
            relay.pause.set()
            if not relay.paused.wait(timeout=1):
                raise AssertionError("relay stall: pause not acknowledged")
            start = time.monotonic()
            print("MRV_RELAY_STALL_PAUSED", flush=True)
            wait_marker("MRV_RELAY_STALL_OBSERVED seconds=6 connected=4 survivors=3", 15)
            if time.monotonic() - start < 6:
                raise AssertionError("relay stall: insufficient pause duration")
            relay.pause.clear()
            print("MRV_RELAY_STALL_FORWARDING_RESTORED", flush=True)
            wait_marker("MRV_RELAY_STALL_LONG_READY victim=1 live=4", 22)
            relay.pause.set()
            if not relay.paused.wait(timeout=1):
                raise AssertionError("relay stall: long pause not acknowledged")
            long_start = time.monotonic()
            print("MRV_RELAY_STALL_LONG_PAUSED", flush=True)
            wait_marker("MRV_RELAY_STALL_LONG_CHECKPOINT seconds=80 connected=4 survivors=3", 90)
            # Keep the sockets blocked until the client has actually returned
            # from cancellation, so a resumed relay cannot mask a deadlock.
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                if client.poll() is not None or victim.poll() is not None or relay.error:
                    raise AssertionError("relay stall: premature exit during cancellation")
                if any(line.startswith("MRV_RELAY_STALL_LONG_CANCEL_OK ")
                       for line in stdout_path.read_text(errors="replace").splitlines()):
                    break
                time.sleep(0.025)
            else:
                raise AssertionError("relay stall: cancellation blocked")
            elapsed = time.monotonic() - long_start
            if elapsed < 80 or not relay.paused.is_set():
                raise AssertionError("relay stall: insufficient long pause duration")
            print(f"MRV_RELAY_STALL_LONG_PAUSE_MEASURED elapsed-ms={int(elapsed * 1000)}", flush=True)
            relay.pause.clear()
            client.wait(timeout=25)
        finally:
            relay.pause.clear()
            if client.poll() is None:
                client.kill()
                client.wait(timeout=5)
            print(stdout_path.read_text(errors="replace")[-12000:], flush=True)
            print(stderr_path.read_text(errors="replace")[-16000:], flush=True)
    return subprocess.CompletedProcess(command, client.returncode,
                                       stdout_path.read_text(errors="replace"),
                                       stderr_path.read_text(errors="replace"))


def test_multi(app, root, fixture, native_probe=None, wrapper_only=False, workspace=False, network_fault=False, relay_stall=False):
    """Four simultaneous servers with non-overlapping color pairs."""
    servers = []
    profiles = []
    logs = []
    with ExitStack() as stack:
        # Keep four port reservations until all distinct ports have been chosen.
        reservations = [stack.enter_context(socket.socket()) for _ in range(4)]
        for sock in reservations:
            sock.bind(("127.0.0.1", 0))
        ports = [sock.getsockname()[1] for sock in reservations]
        for sock in reservations:
            sock.close()
        try:
            for i, port in enumerate(ports):
                prefix = ("native" if native_probe is not None else "wrapper" if wrapper_only
                          else "workspace" if workspace else "network-fault" if network_fault else
                          "relay-stall" if relay_stall else "multi")
                profile = root / f"{prefix}-{i}.vv"
                if relay_stall and i == 1:
                    relay = PausableRelay(port)
                    stack.callback(relay.close)
                client_port = relay.port if relay_stall and i == 1 else port
                profile.write_text(tls.fixture_profile(client_port, root / "trusted.pem", tls.SUBJECT))
                profiles.append(profile)
                log = root / f"{prefix}-{i}.log"
                logs.append(log)
                output = stack.enter_context(log.open("wb"))
                server = subprocess.Popen([
                    str(fixture), str(port), str(root / "trusted.pem"),
                    str(root / "server.pem"), str(root / "server.key"), tls.TICKET,
                    "workspace" if workspace else "display", str(i),
                ], stdout=output, stderr=subprocess.STDOUT)
                servers.append(server)
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                if any(server.poll() is not None for server in servers):
                    raise RuntimeError("multi: fixture exited before ready")
                if all("READY" in log.read_text(errors="replace").splitlines() for log in logs):
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError("multi: fixtures not ready")
            env = {k: v for k, v in os.environ.items() if not k.startswith(("DYLD_", "GST_", "OPENSSL_"))}
            for key in list(env):
                if key.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy", "spice_proxy"):
                    env.pop(key)
            env["NO_PROXY"] = "127.0.0.1"
            env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
            env["GST_REGISTRY"] = str(root / "gst-registry.bin")
            env["MRV_ENABLE_INTEGRATION_PROBES"] = "1"
            exe = app / "Contents" / "MacOS" / "Mac Remote Viewer"
            env["MRV_GLIB_TRACE"] = "1"
            library = app / "Contents" / "Frameworks" / "libspice-client-glib-2.0.8.dylib"
            if library.is_file():
                symbols = subprocess.run(["/usr/bin/nm", "-u", str(library)],
                                         capture_output=True, text=True, timeout=15, check=True)
                candidates = [line for line in symbols.stdout.splitlines()
                              if any(term in line for term in ("context", "longjmp", "setjmp", "g_thread_new"))]
                print("MRV_COROUTINE_IMPORTS")
                print("\n".join(candidates)[:6000])
            if native_probe is not None:
                env["G_DEBUG"] = "fatal-criticals"
                command = [str(native_probe), str(root / "trusted.pem"), *map(str, ports)]
            else:
                mode = ("--loopback-spice-wrapper-probe" if wrapper_only else
                        "--loopback-spice-workspace-probe" if workspace else
                        "--loopback-spice-network-fault-probe" if network_fault else
                        "--loopback-spice-relay-stall-probe" if relay_stall else "--loopback-spice-multi-probe")
                command = [str(exe), mode, *map(str, profiles)]
            if network_fault:
                result = run_network_fault_client(command, root, env, servers[1])
            elif relay_stall:
                result = run_relay_stall_client(command, root, env, relay, servers[1])
            else:
                result = subprocess.run(command, cwd=root, env=env,
                                        capture_output=True, text=True, timeout=540 if workspace else 110)
                print(result.stdout[-12000:])
                if result.stderr:
                    print(result.stderr[-16000:])
            if result.returncode:
                raise AssertionError(f"multi: client failed (exit={result.returncode})")
            if "MRV_GLIB_CRITICAL" in result.stderr or "CRITICAL GLib" in result.stdout:
                raise AssertionError("multi: GLib critical during concurrent sessions")
            lines = result.stdout.splitlines()
            if native_probe is None:
                connect_calls = [line for line in result.stderr.splitlines()
                                 if line.startswith("MRV_CONN_CONNECT session=")]
                expected_connects = 24 if workspace else 4
                # Allocators may reuse a freed GObject address in a later cycle.
                # Each simultaneous batch must still contain four distinct sessions.
                if len(connect_calls) != expected_connects or any(
                        len(set(connect_calls[i:i+4])) != 4 for i in range(0, len(connect_calls), 4)):
                    raise AssertionError(f"probe: expected {expected_connects} connect calls in distinct four-session batches, got {len(connect_calls)}")
                if "MRV_PROBE_WORKSPACE_EMPTY" not in lines:
                    raise AssertionError("probe: normal workspace must remain empty")
            if native_probe is not None:
                if "MRV_NATIVE_MULTI_OK" not in lines:
                    raise AssertionError("native multi: missing success marker")
                keepalive = [line for line in lines if line.startswith("MRV_NATIVE_KEEPALIVE ")]
                expected_keepalive = {(i, channel) for i in range(4) for channel in (1, 2)}
                seen_keepalive = set()
                for line in keepalive:
                    match = re.fullmatch(
                        r"MRV_NATIVE_KEEPALIVE session=(\d+) type=(\d+) id=0 enabled=1 raw=(-?\d+) read=1 idle=30 interval=15 count=3 ok=1",
                        line)
                    if not match:
                        raise AssertionError(f"native multi: invalid keepalive record: {line}")
                    session, channel, raw = map(int, match.groups())
                    key = (session, channel)
                    if raw == 0 or key not in expected_keepalive or key in seen_keepalive:
                        raise AssertionError(f"native multi: invalid or duplicate keepalive record: {line}")
                    seen_keepalive.add(key)
                if len(keepalive) != 8 or seen_keepalive != expected_keepalive:
                    raise AssertionError(f"native multi: missing socket keepalive evidence: {keepalive}")
                print("MRV_NATIVE_KEEPALIVE_OK sessions=4 channels=8 idle=30 interval=15 count=3", flush=True)
            elif wrapper_only:
                for marker in ("MRV_CALLBACK_FIFO_OK sessions=4 events=512",
                               "MRV_CALLBACK_STALE_FENCE_OK sessions=4",
                               "MRV_WRAPPER_MULTI_OK"):
                    if lines.count(marker) != 1:
                        raise AssertionError(f"wrapper multi: missing or repeated {marker}")
            elif workspace:
                switches = [line for line in lines if line.startswith("MRV_WORKSPACE_SWITCH_OK ")]
                expected = [f"MRV_WORKSPACE_SWITCH_OK step={step} selected={selected} live=4"
                            for step, selected in enumerate((0, 1, 2, 3, 0, 2, 1, 3) * 3)]
                if switches != expected:
                    raise AssertionError("workspace: incomplete SwiftUI selection checks")
                validate_workspace_soak(lines)
                validate_workspace_churn(lines)
                validate_workspace_graphics(lines)
                for marker in ("MRV_WORKSPACE_SOAK_OK seconds=120 checkpoints=7",
                               "MRV_WORKSPACE_BACKGROUND_CLOSE_OK selected=3 live=3",
                               "MRV_WORKSPACE_ACTIVE_CLOSE_OK selected=2 live=2",
                               "MRV_WORKSPACE_CLEANUP_BEGIN",
                               "MRV_WORKSPACE_CLEANUP_STATE sessions=0 views=0 disconnected=4 normal=0",
                               "MRV_WORKSPACE_OK"):
                    if lines.count(marker) != 1:
                        raise AssertionError(f"workspace: missing {marker}")
            elif relay_stall:
                markers = [line for line in lines if line.startswith("MRV_RELAY_STALL_")]
                expected = ["MRV_RELAY_STALL_READY victim=1 live=4",
                            "MRV_RELAY_STALL_OBSERVED seconds=6 connected=4 survivors=3",
                            "MRV_RELAY_STALL_RESUMED live=4",
                            "MRV_RELAY_STALL_LONG_READY victim=1 live=4"]
                expected += [f"MRV_RELAY_STALL_LONG_CHECKPOINT seconds={seconds} connected=4 survivors=3"
                             for seconds in (20, 40, 60, 80)]
                if len(markers) != 11 or markers[:8] != expected or markers[9:] != [
                        "MRV_RELAY_STALL_LONG_ISOLATION_OK survivors=3", "MRV_RELAY_STALL_OK"]:
                    raise AssertionError("relay stall: incomplete ordered markers")
                cancelled = re.fullmatch(r"MRV_RELAY_STALL_LONG_CANCEL_OK elapsed-ms=(\d+)", markers[8])
                if not cancelled or int(cancelled.group(1)) >= 5000:
                    raise AssertionError("relay stall: missing bounded cancellation")
                validate_multi_metrics(lines, relay_stall=True)
            elif network_fault:
                markers = [line for line in lines if line.startswith("MRV_NETWORK_FAULT_")]
                if (len(markers) != 4 or markers[0] != "MRV_NETWORK_FAULT_READY victim=1 live=4" or
                        markers[2:] != ["MRV_NETWORK_FAULT_ISOLATION_OK victim=1 survivors=3",
                                        "MRV_NETWORK_FAULT_OK"]):
                    raise AssertionError("network fault: incomplete ordered isolation markers")
                terminal = re.fullmatch(r"MRV_NETWORK_FAULT_TERMINAL victim=1 elapsed-ms=(\d+)", markers[1])
                if not terminal or int(terminal.group(1)) > 10000:
                    raise AssertionError("network fault: missing bounded terminal transition")
                validate_multi_metrics(lines, network_fault=True)
            else:
                phases = [line for line in lines if line.startswith("MRV_MULTI_PHASE_OK ")]
                if phases != [f"MRV_MULTI_PHASE_OK active={i} live=4 targets=60,15" for i in range(4)]:
                    raise AssertionError("multi: missing foreground/background phases")
                if lines.count("MRV_CANVAS_RENDERER_LIFECYCLE_OK") != 1:
                    raise AssertionError("multi: missing canvas renderer lifecycle gate")
                if "MRV_MULTI_CLOSE_OK live=3" not in lines or "MRV_MULTI_OK" not in lines:
                    raise AssertionError("multi: missing close/isolation success")
                validate_multi_metrics(lines)
        finally:
            # Give the peer disconnects a bounded interval to drain on each
            # fixture's GLib loop before requesting orderly VM shutdown.
            time.sleep(0.5)
            for server in servers:
                if server.poll() is None:
                    server.terminate()
            for server, log in zip(servers, logs):
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)
                print(f"{log.stem}: exit={server.returncode}")
                print(log.read_text(errors="replace")[-4000:])
        for index, (server, log) in enumerate(zip(servers, logs)):
            lines = log.read_text(errors="replace").splitlines()
            killed = network_fault and index == 1
            if server.returncode != (-9 if killed else 0):
                raise AssertionError(f"{log.stem}: unexpected exit")
            sizes = [re.fullmatch(r"FIXTURE_QXL_BYTES (\d+)", line)
                     for line in lines if line.startswith("FIXTURE_QXL_BYTES ")]
            if len(sizes) != 1 or sizes[0] is None or not 0 < int(sizes[0].group(1)) < 16 * 1024 * 1024:
                raise AssertionError(f"{log.stem}: unexpected standard QXL memslot size")
            for channel in ("MAIN", "DISPLAY"):
                initialized = [line for line in lines if line.startswith(f"{channel}_INITIALIZED ")]
                if initialized != [f"{channel}_INITIALIZED tls=1"] * (6 if workspace else 1):
                    raise AssertionError(f"{log.stem}: unexpected channels: {initialized}")
            if killed:
                # SIGKILL cannot emit orderly teardown counters. TLS channel
                # initialization and real client pixel samples were required.
                continue
            counts = [re.fullmatch(r"DRAW_COUNTS submitted=(\d+) consumed=(\d+) released=(\d+)", line)
                      for line in lines if line.startswith("DRAW_COUNTS ")]
            if len(counts) != 1 or counts[0] is None:
                raise AssertionError(f"{log.stem}: missing counters")
            submitted, consumed, released = map(int, counts[0].groups())
            if not 0 < consumed <= submitted or not 0 <= released <= consumed:
                raise AssertionError(f"{log.stem}: invalid draw lifecycle")
    print("Native four-session channel checks passed." if native_probe is not None
          else ("Wrapper four-session channel checks passed." if wrapper_only
                else "Real SwiftUI workspace checks passed." if workspace
                else "Real four-session display isolation checks passed."))


def test_clipboard_isolation(app, root, fixture, late=False, reactivate=False):
    servers = []
    profiles = []
    prefix = "clipboard-reactivate" if reactivate else "clipboard-late" if late else "clipboard-isolation"
    request_gate = root / f"{prefix}-request"
    send_gate = root / f"{prefix}-send"
    delivered_gate = root / f"{prefix}-delivered"
    with ExitStack() as stack:
        try:
            for role in range(2):
                with socket.socket() as reserved:
                    reserved.bind(("127.0.0.1", 0))
                    port = reserved.getsockname()[1]
                profile = root / f"{prefix}-{role}.vv"
                profile.write_text(tls.fixture_profile(port, root / "trusted.pem", tls.SUBJECT))
                profiles.append(profile)
                log = root / f"{prefix}-{role}.log"
                output = stack.enter_context(log.open("wb"))
                cmd = [str(fixture), str(port), str(root / "trusted.pem"),
                       str(root / "server.pem"), str(root / "server.key"), tls.TICKET,
                       "agent-clipboard-late" if late else "agent-clipboard-isolation", str(role)]
                if late:
                    cmd.append(str(send_gate))
                server = subprocess.Popen(cmd, stdout=output, stderr=subprocess.STDOUT)
                servers.append((role, server, log))
                deadline = time.monotonic() + 10
                while time.monotonic() < deadline:
                    if server.poll() is not None:
                        raise RuntimeError(f"isolation fixture {role} exited early")
                    if "READY" in log.read_text(errors="replace").splitlines():
                        break
                    time.sleep(0.05)
                else:
                    raise RuntimeError(f"isolation fixture {role} not ready")
            env = {k: v for k, v in os.environ.items() if not k.startswith(("DYLD_", "GST_", "OPENSSL_"))}
            for key in list(env):
                if key.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy", "spice_proxy"):
                    env.pop(key)
            env["NO_PROXY"] = "127.0.0.1"
            env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
            env["GST_REGISTRY"] = str(root / "gst-registry.bin")
            env["MRV_ENABLE_INTEGRATION_PROBES"] = "1"
            exe = app / "Contents" / "MacOS" / "Mac Remote Viewer"
            if late:
                app_log = root / f"{prefix}-app.log"
                app_err = root / f"{prefix}-app.err"
                with app_log.open("wb") as out, app_err.open("wb") as err:
                    mode = "--loopback-spice-clipboard-reactivate-probe" if reactivate else "--loopback-spice-clipboard-late-probe"
                    proc = subprocess.Popen([str(exe), mode,
                                             *map(str, profiles), str(request_gate), str(delivered_gate)],
                                            cwd=root, env=env, stdout=out, stderr=err)
                    try:
                        deadline = time.monotonic() + 45
                        while proc.poll() is None and time.monotonic() < deadline:
                            peer_lines = servers[1][2].read_text(errors="replace").splitlines()
                            app_lines = app_log.read_text(errors="replace").splitlines()
                            if "AGENT_LATE_REQUEST_RECEIVED" in peer_lines:
                                request_gate.touch()
                            if "MRV_CLIP_LATE_A_READY" in app_lines and request_gate.exists():
                                send_gate.touch()
                            if "AGENT_LATE_DATA_DRAINED" in peer_lines and send_gate.exists():
                                delivered_gate.touch()
                            time.sleep(0.025)
                        if proc.poll() is None:
                            raise RuntimeError("late clipboard probe timed out")
                    finally:
                        if proc.poll() is None:
                            proc.kill()
                            proc.wait(timeout=5)
                    result = subprocess.CompletedProcess(proc.args, proc.returncode,
                        app_log.read_text(errors="replace"), app_err.read_text(errors="replace"))
            else:
                result = subprocess.run([str(exe), "--loopback-spice-clipboard-isolation-probe",
                                         *map(str, profiles)], cwd=root, env=env, capture_output=True,
                                        text=True, timeout=35)
            print(result.stdout[-6000:])
            if result.stderr:
                print(result.stderr[-6000:])
            expected = ["MRV_CLIP_ISOLATION_B_OK", "MRV_CLIP_ISOLATION_BACKGROUND_OK",
                        "MRV_CLIP_ISOLATION_A_OK", "MRV_CLIP_ISOLATION_OK"]
            if late:
                expected = ["MRV_CLIP_ISOLATION_B_OK", "MRV_CLIP_ISOLATION_BACKGROUND_OK",
                            "MRV_CLIP_LATE_REQUEST_CONFIRMED", "MRV_CLIP_ISOLATION_A_OK",
                            "MRV_CLIP_LATE_A_READY", "MRV_CLIP_LATE_PRESERVED_OK", "MRV_CLIP_ISOLATION_OK"]
                if reactivate:
                    expected.insert(expected.index("MRV_CLIP_LATE_A_READY"), "MRV_CLIP_LATE_REACTIVATED")
            actual = [line for line in result.stdout.splitlines()
                      if line.startswith(("MRV_CLIP_ISOLATION_", "MRV_CLIP_LATE_"))]
            if result.returncode != 0 or actual != expected:
                raise AssertionError(f"clipboard isolation app lifecycle: {actual}")
        finally:
            for role, server, log in servers:
                if server.poll() is None:
                    server.terminate()
            for role, server, log in servers:
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)
                print(f"clipboard isolation fixture {role}: exit={server.returncode}")
                print(log.read_text(errors="replace")[-6000:])
        for role, server, log in servers:
            lines = log.read_text(errors="replace").splitlines()
            if server.returncode != 0 or [line for line in lines if line.startswith("MAIN_INITIALIZED ")] != ["MAIN_INITIALIZED tls=1"]:
                raise AssertionError(f"isolation fixture {role}: invalid TLS lifecycle")
            required = ["AGENT_CLIP_HOST_UTF8_OK", "AGENT_CLIP_GUEST_REQUEST",
                        "AGENT_CLIP_RESULT host=1 guest-request=1 guest-sent=1",
                        f"AGENT_ISOLATION_RESULT role={role} probes={3 if role == 0 else 0} grabs=1 requests={2 if late and role == 1 else 1} data=1"]
            if any(lines.count(marker) != 1 for marker in required):
                raise AssertionError(f"isolation fixture {role}: unexpected clipboard exchange/counts")
            if late and role == 1:
                late_markers = [line for line in lines if line.startswith("AGENT_LATE_")]
                if late_markers != ["AGENT_LATE_GRAB_SENT", "AGENT_LATE_REQUEST_RECEIVED",
                                    "AGENT_LATE_DATA_SENT", "AGENT_LATE_DATA_DRAINED",
                                    "AGENT_LATE_RESULT requested=1 sent=1 drained=1"]:
                    raise AssertionError(f"late clipboard fixture: invalid lifecycle {late_markers}")
                if not all(gate.exists() for gate in (request_gate, send_gate, delivered_gate)):
                    raise AssertionError("late clipboard fixture: missing synchronization barriers")
            probes = [line for line in lines if line.startswith("AGENT_ISOLATION_PROBE ")]
            if probes != ([f"AGENT_ISOLATION_PROBE stage={i}" for i in range(1, 4)] if role == 0 else []):
                raise AssertionError(f"isolation fixture {role}: missing background attempts")
            if role == 0 and lines.index("AGENT_ISOLATION_PROBE stage=3") >= lines.index("AGENT_CLIP_HOST_GRAB"):
                raise AssertionError("background attempts did not precede foreground exchange")
    print("Real two-session clipboard isolation checks passed.")


def test_scanout_runtime(app, root, drawable=False):
    exe = app / "Contents" / "MacOS" / "Mac Remote Viewer"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DYLD_", "GST_", "OPENSSL_"))}
    env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
    env["GST_REGISTRY"] = str(root / "gst-registry.bin")
    env["MRV_ENABLE_INTEGRATION_PROBES"] = "1"
    mode = "--scanout-drawable-probe" if drawable else "--scanout-runtime-probe"
    result = subprocess.run([str(exe), mode], cwd=root, env=env,
                            capture_output=True, text=True, timeout=30)
    print(result.stdout[-6000:])
    if result.stderr:
        print(result.stderr[-6000:])
    expected = ["MRV_SCANOUT_FULL_COPY_OK", "MRV_SCANOUT_PRIVATE_COPY_OK",
                "MRV_SCANOUT_PARTIAL_COPY_OK", "MRV_SCANOUT_QUEUE_SWITCH_OK",
                "MRV_SCANOUT_NO_RENDERER_OK", "MRV_SCANOUT_QUEUE_RECOVERY_OK",
                "MRV_SCANOUT_STALE_FENCE_OK",
                "MRV_SCANOUT_BOUNDS_OK", "MRV_SCANOUT_CLEANUP_RESET",
                "MRV_SCANOUT_CLEANUP_SURFACE", "MRV_SCANOUT_CLEANUP_SESSION",
                "MRV_SCANOUT_COMPLETION_MAIN", "MRV_SCANOUT_RUNTIME_OK"]
    if drawable:
        index = expected.index("MRV_SCANOUT_STALE_FENCE_OK")
        expected[index:index] = ["MRV_SCANOUT_DRAWABLE_FULL_OK",
                                 "MRV_SCANOUT_DRAWABLE_PARTIAL_PRIVATE_OK",
                                 "MRV_SCANOUT_DRAWABLE_REFRESH_OK"]
    actual = [line for line in result.stdout.splitlines() if line.startswith("MRV_SCANOUT_")]
    budget_lines = [line for line in result.stdout.splitlines()
                    if line.startswith("MRV_GRAPHICS_BUDGET_OK ")]
    if len(budget_lines) != 1:
        raise AssertionError("scanout runtime: missing or repeated graphics allocation budget gate")
    budget = re.fullmatch(r"MRV_GRAPHICS_BUDGET_OK limit=([0-9]+) vectors=9", budget_lines[0])
    if not budget or not 6144 <= int(budget.group(1)) <= 2 * 1024 * 1024 * 1024:
        raise AssertionError("scanout runtime: invalid adaptive graphics budget")
    print(budget_lines[0], flush=True)
    if result.stdout.splitlines().count("MRV_RENDER_PUBLICATION_MAILBOX_OK updates=512") != 1:
        raise AssertionError("scanout runtime: missing publication mailbox gate")
    if result.stdout.splitlines().count("MRV_CURSOR_TEXTURE_LIFETIME_OK") != 1:
        raise AssertionError("scanout runtime: missing cursor texture ownership gate")
    if result.returncode != 0 or actual != expected:
        raise AssertionError(f"scanout runtime: exit={result.returncode}, incomplete GPU copy/cleanup checks {actual}")


def test_clipboard_security(app, root):
    exe = app / "Contents" / "MacOS" / "Mac Remote Viewer"
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DYLD_", "GST_", "OPENSSL_"))}
    env["PATH"] = "/usr/bin:/bin:/usr/sbin:/sbin"
    env["GST_REGISTRY"] = str(root / "gst-registry.bin")
    env["MRV_ENABLE_INTEGRATION_PROBES"] = "1"
    result = subprocess.run([str(exe), "--clipboard-security-probe"], cwd=root, env=env,
                            capture_output=True, text=True, timeout=30)
    print(result.stdout[-6000:])
    if result.stderr:
        print(result.stderr[-6000:])
    expected = ["MRV_CLIP_SECURITY_INVALID_OVERSIZE_DISABLED_OK",
                "MRV_CLIP_SECURITY_GENERATION_OK",
                "MRV_CLIP_SECURITY_OWNED_LIFETIME_OK",
                "MRV_CLIP_SECURITY_LIMITS_OK item=16777216 snapshot=33554432",
                "MRV_CLIP_SECURITY_OK"]
    actual = [line for line in result.stdout.splitlines() if line.startswith("MRV_CLIP_SECURITY_")]
    if result.returncode != 0 or actual != expected:
        raise AssertionError(f"clipboard security: incomplete boundary checks {actual}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--app", type=Path, required=True)
    parser.add_argument("--require-credential-wipe", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="mrv-spice-auth-") as raw:
        root = Path(raw)
        tls.create_certificates(root)
        fixture = root / "spice-auth-fixture"
        compile_fixture(fixture)
        test_case(args.app.resolve(), root, fixture, "valid-ticket", tls.TICKET, True,
                  require_credential_wipe=args.require_credential_wipe)
        test_case(args.app.resolve(), root, fixture, "wrong-ticket", "mrv-ci-other-ticket", False,
                  require_credential_wipe=args.require_credential_wipe)
        test_ticket_expiry(args.app.resolve(), root, fixture)
        test_case(args.app.resolve(), root, fixture, "display", tls.TICKET, True, display=True)
        test_case(args.app.resolve(), root, fixture, "partial", tls.TICKET, True, display=True, partial=True)
        test_case(args.app.resolve(), root, fixture, "agent-full", tls.TICKET, True, agent="full")
        test_case(args.app.resolve(), root, fixture, "agent-limited", tls.TICKET, True, agent="limited")
        test_case(args.app.resolve(), root, fixture, "agent-monitor-full", tls.TICKET, True, agent="monitor-full")
        test_case(args.app.resolve(), root, fixture, "agent-monitor-limited", tls.TICKET, True, agent="monitor-limited")
        test_case(args.app.resolve(), root, fixture, "agent-monitor-resize-full", tls.TICKET, True, agent="monitor-resize-full")
        test_case(args.app.resolve(), root, fixture, "agent-monitor-resize-1280-full", tls.TICKET, True, agent="monitor-resize-1280-full")
        test_case(args.app.resolve(), root, fixture, "agent-clipboard-full", tls.TICKET, True, agent="clipboard-full")
        test_case(args.app.resolve(), root, fixture, "agent-clipboard-invalid-full", tls.TICKET, True, agent="clipboard-invalid-full")
        test_case(args.app.resolve(), root, fixture, "agent-clipboard-bulk-full", tls.TICKET, True, agent="clipboard-bulk-full")
        test_clipboard_security(args.app.resolve(), root)
        test_clipboard_isolation(args.app.resolve(), root, fixture)
        test_clipboard_isolation(args.app.resolve(), root, fixture, late=True)
        test_clipboard_isolation(args.app.resolve(), root, fixture, late=True, reactivate=True)
        test_scanout_runtime(args.app.resolve(), root)
        test_scanout_runtime(args.app.resolve(), root, drawable=True)
        # Run both paths independently even if one fails. Do not weaken or
        # replace the existing production-app integration test.
        failures = []
        native_probe = root / "spice-native-multi"
        try:
            compile_native_probe(args.app.resolve(), native_probe)
            test_multi(args.app.resolve(), root, fixture, native_probe=native_probe)
        except (AssertionError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            failures.append(f"native: {exc}")
            print(f"MRV_NATIVE_FAILURE {exc}", flush=True)
        try:
            test_multi(args.app.resolve(), root, fixture, wrapper_only=True)
        except (AssertionError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            failures.append(f"wrapper: {exc}")
            print(f"MRV_WRAPPER_FAILURE {exc}", flush=True)
        try:
            test_multi(args.app.resolve(), root, fixture)
        except (AssertionError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            failures.append(f"app: {exc}")
            print(f"MRV_APP_FAILURE {exc}", flush=True)
        try:
            test_multi(args.app.resolve(), root, fixture, workspace=True)
        except (AssertionError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            failures.append(f"workspace: {exc}")
            print(f"MRV_WORKSPACE_FAILURE {exc}", flush=True)
        try:
            test_multi(args.app.resolve(), root, fixture, network_fault=True)
        except (AssertionError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            failures.append(f"network-fault: {exc}")
            print(f"MRV_NETWORK_FAULT_FAILURE {exc}", flush=True)
        try:
            test_handshake_stall(args.app.resolve(), root, fixture)
        except (AssertionError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            failures.append(f"handshake-stall: {exc}")
            print(f"MRV_HANDSHAKE_STALL_FAILURE {exc}", flush=True)
        try:
            test_multi(args.app.resolve(), root, fixture, relay_stall=True)
        except (AssertionError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            failures.append(f"relay-stall: {exc}")
            print(f"MRV_RELAY_STALL_FAILURE {exc}", flush=True)
        # The 4K fixture has a deliberately larger QXL memslot. Do not
        # change ordinary server memory/worker release behavior or run it
        # ahead of the existing multi-session regressions.
        try:
            stress_fixture = root / "spice-auth-fixture-4k"
            compile_fixture(stress_fixture, stress=True)
            test_case(args.app.resolve(), root, stress_fixture, "agent-monitor-stress-full",
                      tls.TICKET, True, agent="monitor-stress-full")
        except (AssertionError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
            failures.append(f"4k: {exc}")
            print(f"MRV_4K_FAILURE {exc}", flush=True)
        if failures:
            raise AssertionError("; ".join(failures))
    print("Real SPICE ticket authentication and reconnect checks passed.")


if __name__ == "__main__":
    main()
