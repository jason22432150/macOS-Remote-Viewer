"""Source contract checks complement the Swift tests of bounded logging."""
from pathlib import Path
import unittest
ROOT = Path(__file__).resolve().parents[1] / "MacRemoteViewer"


class PointerDiagnostics(unittest.TestCase):
    def test_actual_click_path_records_boundary_results(self):
        canvas = (ROOT/"Platform/macOS/RemoteDisplayView.swift").read_text()
        controller = (ROOT/"Features/RemoteSession/SessionController.swift").read_text()
        adapter = (ROOT/"Engine/SpiceEngineAdapter.swift").read_text()
        for stage in ("canvasDown", "canvasUp", "captureOnly", "canvasBlocked",
                      "mappingUnavailable", "routerRejected", "routerForwarded"):
            self.assertIn("." + stage, canvas)
        for stage in ("controllerBlocked", "controllerForwarded"):
            self.assertIn("." + stage, controller)
        for stage in ("inputAvailable", "inputUnavailable", "inputMissing", "inputDisabled",
                      "duplicateDown", "unmatchedUp", "nativeClientDown", "nativeClientUp",
                      "nativeServerDown", "nativeServerUp"):
            self.assertIn("." + stage, adapter)

    def test_no_arbitrary_event_data_in_diagnostic_arguments(self):
        for relative in ("Platform/macOS/RemoteDisplayView.swift", "Engine/SpiceEngineAdapter.swift"):
            source = (ROOT / relative).read_text()
            import re
            for args in re.findall(r"engineDidObservePointer\(([^)]+)\)", source):
                self.assertNotIn("event.point", args)
                self.assertNotIn("location", args)
                self.assertNotIn("point", args)
                self.assertNotIn("event.button", args.lower())
