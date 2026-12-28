import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
class FileTransferContract(unittest.TestCase):
    def test_rate_uses_transfer_progress_and_periodic_display(self):
        job = (ROOT / "MacRemoteViewer/App/FileTransferJob.swift").read_text()
        bar = (ROOT / "MacRemoteViewer/App/ContentView.swift").read_text()
        self.assertIn("FileTransferRate(startedAt:", job)
        self.assertIn("rate.record(sent:", job)
        self.assertIn("TimelineView(.periodic", bar)
        self.assertIn("fileTransfer.rateStatus", bar)
    def test_transfer_messages_do_not_resize_remote_canvas(self):
        src = (ROOT / "MacRemoteViewer/App/ContentView.swift").read_text()
        self.assertNotIn(".safeAreaInset(", src,
                         "Transfer status must not reduce the remote viewport")
        workspace = src.split("private var sessionWorkspace:", 1)[1].split(
            "private var transferOverlay:", 1)[0]
        self.assertIn(".overlay(alignment: .bottomTrailing)", workspace)
        self.assertIn("transferOverlay", workspace)
        self.assertLess(workspace.index("transferOverlay"),
                        workspace.index("SessionStatusBar(controller:"))
        self.assertIn(".allowsHitTesting(false)", src)
    def test_collapsed_transfer_preserves_rate_and_does_not_cancel(self):
        src = (ROOT / "MacRemoteViewer/App/ContentView.swift").read_text()
        overlay = src.split("private var transferOverlay:", 1)[1].split(
            "private var transferCardBackground:", 1)[0]
        self.assertIn("if transferCollapsed", overlay)
        self.assertIn("compactTransferBar", overlay)
        self.assertNotIn(".frame(width: 360)", overlay.split("if transferCollapsed", 1)[1].split("else", 1)[0])
        collapsed = src.split("private var compactTransferBar:", 1)[1].split(
            "private var transferBar:", 1)[0]
        self.assertIn("fileTransfer.fraction", collapsed)
        self.assertIn("transferRateLabel", collapsed)
        self.assertIn("TimelineView(.periodic", collapsed)
        self.assertIn(".allowsHitTesting(false)", collapsed)
        self.assertIn(".fixedSize(horizontal: true", collapsed)
        self.assertIn("transferDisclosureButton", collapsed)
        action = src.split("private var transferDisclosureButton:", 1)[1].split(
            "private var compactTransferBar:", 1)[0]
        self.assertIn("transferCollapsed.toggle()", action)
        self.assertNotIn("fileTransfer.cancel()", action)
        self.assertNotIn("fileTransfer.clear()", action)
    def test_drop_routes_connection_files_separately(self):
        src = (ROOT / "MacRemoteViewer/App/ContentView.swift").read_text()
        self.assertIn("FileDropPolicy.classify", src)
        self.assertIn("connectionGeneration", src)
        self.assertIn("TransferConfirmation", src)
    def test_native_spice_async_copy_finish_and_cancel(self):
        src = (ROOT / "BuildSupport/cocoaspice/file-transfer.inc").read_text() + (ROOT / "BuildSupport/cocoaspice/file-transfer-method.inc").read_text()
        for token in ("spice_main_channel_file_copy_async", "spice_main_channel_file_copy_finish",
                      "g_cancellable_cancel", "VD_AGENT_CAP_FILE_XFER_DISABLED", "sessionReadOnly",
                      "g_object_unref", "dispatch_get_main_queue"):
            self.assertIn(token, src)
    def test_native_overlay_is_applied(self):
        src = (ROOT / "BuildSupport/cocoaspice/overlay.py").read_text()
        self.assertIn("overlay_file_transfer(checkout)", src)
    def test_staging_is_bounded_and_refuses_symlinks(self):
        src = (ROOT / "MacRemoteViewer/Core/Connection/FileTransfer.swift").read_text()
        self.assertIn("O_NOFOLLOW", src)
        self.assertIn("O_EXCL", src)
        self.assertIn("S_IFREG", src)
        self.assertIn("Task.checkCancellation()", src)
if __name__ == "__main__":
    unittest.main()
