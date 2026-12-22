# Windows QXL / VirtIO GPU driver installation plan
**Goal:** single-purpose, user-confirmed QXL or VirtIO GPU display driver installation on explicitly bound Windows guests.
**Architecture:** separate typed PVE client, verified managed session, fixed guest operations, private credentials, explicit user action.
**Spec:** ../specs/2026-12-22-qxl-design.md

- [x] Test HTTPS origin validation, request routing, fixed payloads and redirect/response boundaries.
- [x] Bind a newly opened session from PVE's spiceproxy endpoint to that exact target; revalidate the VM UUID inside the guest. Tests cover wrong OS, UUID, unexpected responses, and stale/disabled sessions.
- [x] Pin upstream driver package file digests. Before install require a matching read-only CD-ROM, matching PnP device, trusted catalog, no conflicting existing driver. Verify the device again after install, distinguish reboot required, no silent retries.
- [x] Add localized managed connection/confirmation UI, optional per-target Keychain storage, recovery instructions and fixed media preparation recipe.
- [ ] Verify the official Fedora VirtIO 0.1.302-1 Windows 11 x64 GPU package, add a hardware/OS/config-aware selection policy, and test exact VirtIO ID, incompatible devices, and read-only resolution service states. No automatic resolution service changes.
- [ ] Run core and simulated management API tests, build/typecheck app and obtain draft PR CI. No native guest install during development.
