# Native SPICE drag-and-drop transfer

Approved design: .vv files retain their connection-import path; ordinary files dropped on an active session require confirmation of that exact destination. Send copies over the existing TLS SPICE channel using spice_main_channel_file_copy_async, show progress/cancel/failure, preserve originals. Reject mixed connection/data drops, non-files and symlinks; secure private staging prevents re-opening a swapped source via the native library. Never transmit .vv tickets; no remote shell, network share or credentials. Bound each batch to 32 files and 8 GiB, document guest destination is selected by guest agent rather than drop location.

- Add pure drop policy + secure staging tests, then implement; native worker overlay uses GFile, GCancellable, finish result, and bounded callbacks.
- Add session-generation-bound confirmation and transfer status, cancel on disconnect and prevent wrong-session rerouting.
- Verify overlay against pinned source, run portable tests and macOS build (not on user's personal Mac). No main merge before native tests pass.
