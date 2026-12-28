# Nonmodal remote display repair

## Approved behavior

- Keep the repair utility in a compact, independent draggable window. Prefer an adjacent location on the same screen that avoids covering the active remote canvas. Do not attach a sheet or intercept the workspace.
- Use the existing toolbar repair entry point, with session-specific status and a way to reopen the utility. Closing/minimizing merely changes its presentation; it is not a cancellation or an install approval.
- Preserve the selected session's observed connection, SPICE Agent, current/requested resolution, and exact delivery stage. Progress must represent real work: indeterminate when only a running flag is available.
- Manual steps, save-kit workflow, and installation confirmation remain available without blocking ordinary remote keyboard and pointer input. A separate managed connection still requires the existing credentials and authority checks.
- Never submit an installation merely by opening, reopening, hiding, or switching tabs. The explicit confirmation must remain bound to the correct available session and generation. Do not change the PVE/guest install protocols.
- The utility must not leak stale approval after a session is replaced, disconnected, or closed; session close and app shutdown clean up associated utility state. Do not report an already-submitted guest operation as cancelled, or send it again automatically.

## Implementation sequence

1. Add portable source-contract regression tests in `GuestTools/test_nonmodal_display_repair.py`; verify the original modal source fails those regressions.
2. In the App target, use a retained model-owned nonmodal AppKit panel/hosting view associated with the appropriate session. Remove the workspace's repair sheet, replace the toolbar/menu entry points, and keep transient visual presentation separate from underlying work.
3. In the existing repair UI, put manual instructions and explicitly confirmed install actions inside the utility rather than opening blocking modal dialogs. Preserve the identity/lifecycle checks, truthful result notices, and existing guest and MCP diagnostic behavior.
4. Run the portable regression suite and all existing guest-tool tests; inspect the candidate diff. Validate macOS source compilation and real window behavior on a cloud Apple Silicon macOS agent, without accessing any real guest.

## Validation checklist (native macOS)

Use synthetic/injected local test connections and fixture data only; do not install drivers, start repair services, or use real guest credentials. Record PASS/FAIL/NOT RUN separately; source assertions alone do not establish AppKit behavior.

- [ ] Build the App target using the pinned project prerequisites; run `swift test` and the existing integration probes supported by the runner.
- [ ] Open the actual workspace; invoke the real toolbar repair item. Confirm a separate utility window with no workspace sheet/scrim or modal session, and inspect its position relative to the workspace.
- [ ] Verify the window is movable and its native close/minimize controls are usable. Reopen from the toolbar and confirm the intended panel is reused, not duplicated.
- [ ] With the utility visible, click the remote canvas and send a distinguishable keyboard and mouse event through the synthetic session. Confirm that canvas input is delivered and that the panel does not intercept the event or immediately reacquire focus.
- [ ] With the utility visible, move and resize the workspace and interact with the utility. Requested/reported geometry must retain the original meaning; do not claim resize success unless the reported geometry supports it.
- [ ] Open manual instructions and the explicit installation confirmation state (fixture only). The workspace must still receive input; choose the cancel/back action and verify no submission.
- [ ] Begin a delayed synthetic check, close/minimize the utility, and reopen it. Progress/result state must survive; the close must not trigger a second check or an installation.
- [ ] With two simulated sessions, verify each toolbar opens its own correctly identified status/confirmation. Switch tabs or disconnect/reconnect while a stale approval is pending, then attempt confirmation and verify no unauthorized submission.
- [ ] Close a session with its utility visible or hidden. Verify that the associated utility is cleaned up without touching another session's window; verify shutdown does not leave orphaned windows or tasks.
- [ ] Run existing MCP diagnostics tests and ensure the utility has not changed operation approval or session context.

## Linux verification

```sh
python3 -B -m unittest discover -s GuestTools -p 'test_nonmodal_display_repair.py' -v
python3 -B -m unittest discover -s GuestTools -p 'test_*.py' -v
git diff --check
```
