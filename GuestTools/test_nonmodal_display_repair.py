"""Portable source-level regressions for the AppKit/SwiftUI repair entry point.

Native window event delivery, focus, retained state, and real task behavior
must additionally be verified on a macOS runner (see the companion plan).
"""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "MacRemoteViewer" / "App"


class NonmodalDisplayRepair(unittest.TestCase):
    def setUp(self):
        self.content = (APP / "ContentView.swift").read_text()
        self.toolbar = (APP / "RemoteSessionView.swift").read_text()
        self.model = (APP / "AppModel.swift").read_text()
        self.repair = (APP / "QXLInstallSheet.swift").read_text()
        self.all_app = "\n".join(p.read_text() for p in APP.glob("*.swift"))

    def test_repair_opens_from_toolbar_without_workspace_sheet(self):
        self.assertNotIn("model.qxlPanel", self.content)
        self.assertNotIn("QXLInstallSheet(", self.content)
        self.assertIn("model.showRepair", self.toolbar)
        self.assertIn("NSPanel", self.all_app)
        self.assertIn("NSHostingView", self.all_app)

    def test_packaged_probe_exercises_same_utility_as_production(self):
        # The fixture must use the real presentation path so future changes
        # cannot leave a second, obsolete view initializer in the app target.
        for path in APP.glob("*.swift"):
            if path.name != "RepairUtility.swift":
                self.assertNotIn("QXLInstallSheet(", path.read_text(), path.name)
        probe_source = (APP / "MacRemoteViewerApp.swift").read_text()
        probe = probe_source.split("private func runDisplayRepairProbe()", 1)[1]
        probe = probe.split("func applicationDidFinishLaunching", 1)[0]
        for evidence in ("RepairUtility(", "utility.show()", "utility.hide()",
                         "utility.dispose()", "NSApp.modalWindow == nil",
                         "DisplayRepairAssets.payload()", "DisplayRepairAssets.archive(",
                         "MRV_DISPLAY_REPAIR_APP_OK local-only bundled-kits=2"):
            self.assertIn(evidence, probe)

    def test_repair_has_no_blocking_manual_or_confirmation_dialog(self):
        # Explicit confirmation remains required, but it must be presented
        # inside the independent repair utility, not as an AppKit/SwiftUI modal.
        for forbidden in (".sheet(", ".alert(", ".confirmationDialog(", ".runModal("):
            self.assertNotIn(forbidden, self.repair)
        self.assertIn("DisplayRepairManual(", self.repair)
        self.assertIn("確認安裝", self.repair)
        self.assertIn("stillActive:", self.repair)

    def test_utility_can_hide_without_being_destroyed(self):
        self.assertIn("RepairUtility", self.model)
        self.assertIn("orderOut(", self.all_app)
        self.assertNotIn(".interactiveDismissDisabled(", self.repair)
        self.assertNotIn(".onDisappear { task?.cancel()", self.repair)

    def test_background_connect_freezes_request_and_preserves_selected_tab(self):
        self.assertIn("let enteredSecret = secret", self.repair)
        self.assertIn("let saveCredential = remember", self.repair)
        self.assertIn("selectNewTab:", self.repair)
        self.assertIn("selecting: selectNewTab", self.model)

    def test_selection_change_revokes_pending_authorization_synchronously(self):
        self.assertIn("invalidateRepairSelection()", self.model)
        self.assertIn("job.authorityEpoch == epoch", self.repair)
        self.assertIn("invalidateAuthority()", self.all_app)

    def test_repair_exposes_observed_resolution_status(self):
        for observation in ("lastSentResolution", "displaySize", "supportsMonitorsConfig"):
            self.assertIn(observation, self.repair)
        self.assertIn("ProgressView(", self.repair)


if __name__ == "__main__":
    unittest.main()
