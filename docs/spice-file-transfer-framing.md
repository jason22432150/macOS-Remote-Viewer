# Windows SPICE file transfer framing compatibility

## Failure and scope

Two large transfers (about 2.96 GB each) reached the Windows vdagent
0.13.0 start handler. In both runs, a clipboard grab and control command 4
were logged immediately before `handle_chunk::Invalid protocol`, followed
by the agent stopping and its service restarting it. The proxy connection
and guest free disk space were not the failure observed. This identifies a
strong framing/clipboard interaction hypothesis, not a proven general 2 GB limit.

The pinned Windows agent's `handle_chunk` uses `_in_msg_pos` to assemble
multi-part messages. Clipboard handling can reset the incoming message state
with `cleanup_in_msg()`; a subsequent file-data continuation then looks like
a fresh header. Upstream spice-gtk 0.43 queues each 64 KiB file read as one
logical message split over multiple agent frames. The file receiver accepts
repeated DATA records for one transfer ID, counting the total bytes.

## Mitigation

The hardened spice-gtk candidate emitter splits **only file-data** into
independent complete agent messages no larger than `VD_AGENT_MAX_DATA_SIZE`
(including both packed headers). At the current 2 KiB frame size, each logical
record has at most 2016 bytes of file payload. Existing buffered disk reads,
token accounting, queue flushing, transfer ID, success/cancel protocol, and
other agent messages remain intact. Empty files still emit exactly one DATA
record. This avoids partial file DATA state across clipboard/control events
without disabling clipboard or changing mouse/monitor behavior. The app's
8 GiB staging limit is not a guarantee of guest support.

## Reproduce and verify

The source-checksum-bound regression test compiles the actual patched
`file_xfer_queue_msg_to_agent` with a recording queue. It checks empty,
boundary, boundary+1, 4 KiB and 64 KiB payloads, exact reassembly and one wake.
The unmodified upstream function fails at 2017 bytes (2049-byte logical
record); the candidate passes. Run:

```sh
python3 BuildSupport/test-spice-file-xfer-framing.py --archive /path/to/spice-gtk-0.43.tar.xz
```

The personal build and native candidate CI run this regression against the
same verified source archive. Build and package the **candidate runtime**
(not the unpatched Homebrew baseline). A real Windows VM must still verify
a small synthetic file plus progressively larger synthetic files by SHA-256,
including clipboard changes during transfer, and observe an uninterrupted
agent. Do not claim the reported large transfer is fixed until that test
passes. No Windows agent binary or security settings are modified.
