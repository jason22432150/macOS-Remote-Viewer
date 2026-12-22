# SPICE resize delivery: isolate the failing boundary

Real Kali QXL: the same 1280×800 can be applied from XFCE and reported correctly by Viewer but times out from an App request. Other App presets similarly fail; Windows with Microsoft Basic Display Adapter is a separate observation. The existing synthetic SPICE test shows a real 1024×768 config arrives at a synthetic guest and a new surface is reported. No reliable evidence yet identifies the real VM failure as a defect in the Viewer, QXL, or vdagent.

The CocoaSpice caller discards the send result and the Controller currently records a sent size before the adapter can find a display or worker main channel. In pinned Spice-GTK 0.43, TRUE means local queue and channel wakeup, not remote receipt or acceptance. Preserve the existing send sequence and retry policy; test and report its actual outcome before changing sizing, transport, or the guest.

1. Add Controller tests proving separation of requested, waiting-display, native queue or rejection, and guest-reported target, including stale receipts, retries and disconnect reset. No credentials or host fields.
2. Report a bounded, generation-correlated trace through SpiceEngine adapter and an overlay against pinned CocoaSpice, capturing worker state and Spice-GTK result, display/monitor IDs and agent capability. No additional resends. Extend the resolution popover and MCP read-only status/recent events, retaining old fields.
3. Verify overlay shape, unit suite, and independent known-good synthetic 1280×800 via actual encrypted loopback system; require send result, config on the SPICE wire, returned frame and no misleading success on the unchanged-display case. This is a control case, not real guest validation.
4. Deliver separate stacked draft and ARM64 CI preview. Only root can run a comparison in the real user environment. Record the exact same-VM retest and what remains unknown.
