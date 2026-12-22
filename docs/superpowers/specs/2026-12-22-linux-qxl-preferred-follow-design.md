# Linux QXL/X11 preferred-mode helper

In the same Kali Xfce/QXL VM, Viewer requests for 1280×800 and 1280×720 produced separate DRM hotplug events and changed the advertised RandR preferred mode, while the active mode stayed unchanged. The guest immediately applied each mode with `xrandr --output Virtual-1 --preferred` and Viewer reported the new size. Starting from a previously applied preferred mode did not make Xfce follow the next one. This is a guest-side workaround for that case, not a change to SPICE delivery. Windows with a Microsoft Basic Display Adapter is a separate case.

## Approaches

- Document one manual preferred-mode command. Keep this as the safe fallback, but it does not follow changes.
- Give the user an optional local Python 3 watcher. On the matching single-output QXL X11 guest only, it applies newly advertised, stable, bounded preferred sizes. This is the chosen approach.
- Modify the macOS Viewer, QXL/vdagent or Xfce to force the guest mode. This would change unrelated clients or the desktop/driver itself and is outside scope.

## Contract

The helper stays outside the macOS app. It creates no service, listener, config or autostart, needs no root, takes no target/session/command arguments, and never installs or executes itself remotely. By default / with `--check` it only observes the local X11 session; only explicit `--watch` may set a mode. Check the QXL kernel driver and exactly one connected QXL Virtual connector matching the only active RandR output; no Wayland, Windows, remote DISPLAY, multi-display, mirroring, rotation or custom modes. Use the fixed XRandR executable in C locale without a shell; output is limited to fixed messages and validated geometry.

Watch begins without applying anything, even if active differs from preferred. A distinct new preferred size must be stable in two consecutive samples; multiple preferred refresh rates for one size are one preferred size. The active mode (dimensions and refresh) must stay unchanged and the snapshot is revalidated immediately before applying the explicit listed mode. Success requires reading back the same active dimensions. An external mode change, changed output or rejected command stops the watcher rather than fighting the user; Ctrl+C leaves the current resolution untouched. No retry. This detects observable changes, not the source of an external change or an unobservable change in the revalidation race. Re-run `--watch` to opt in again. Unsupported or ambiguous preferred data fails closed. No new XRandR modes are created.

## Verification

Run parser, sysfs, guard and watch tests with real helper functions and synthetic RandR transitions; include Linux CLI rejection tests. Do not install/run the helper on a real guest without consent. Do not claim real-guest helper validation from the manual XRandR test.

## Real-Kali follow-up: retained active timing

Kali's list can drop the previous size-specific timing even while its CRTC still uses it. The helper now reads one coherent verbose snapshot. It checks the selected connector's unique active CRTC and identity transform, matches the active header's mode ID to one timing with the same screen/CRTC dimensions and a valid refresh, and accepts an unflagged globally retained active timing as a source of identity only. A target still has to be marked preferred under the selected output, pass dimensional bounds, remain stable, and preserve the observed active mode identity up to the final read. Apply the exact advertised XRandR mode ID; require mode ID, size and refresh to match on readback. This is needed for consecutive preferred updates, not permission to follow an unverified mode.
