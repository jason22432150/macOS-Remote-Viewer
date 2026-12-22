# Linux QXL preferred-mode follow implementation

**Goal:** Let an opted-in user follow genuinely new QXL preferred modes on a single Linux X11 display without fighting an observed manual mode change.

**Approach:** Standalone stdlib Python helper. No macOS resize behavior, MCP, network, guest installation, driver configuration or release change.

1. Test XRandR formats (including 59.96+/59.81+/59.91+), multiple/ambiguous/inactive outputs, sysfs QXL driver, local non-root X11 guard, safe startup, two-sample stability, last recheck, exact bounded request and readback, manual refresh override and no retry. Run before implementation (RED), then implement and run (GREEN).
2. Add `GuestTools/qxl_preferred.py` CLI; non-watch is read-only. Exercise help and supported refusal paths.
3. Fix README's Linux workaround to `--preferred` and link `docs/linux-qxl-resize.md`. Correct other obsolete advice including the App help text. Add a dedicated Ubuntu test to the existing CI.
4. Run the tests, any applicable Swift checks, inspect the diff, obtain an independent review, and create a stacked Draft PR on `fix/resize-transport-diagnostics`. Deliver the exact source rev and CI; keep this distinct from real guest testing. No merge, release, deployment or VM changes.
