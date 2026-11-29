import importlib.util
from pathlib import Path
import unittest
spec = importlib.util.spec_from_file_location("gate", Path(__file__).with_name("gst-high-res-gate.py"))
gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

class GateTests(unittest.TestCase):
    def test_known_edge_signature(self):
        row = {"status":"decode-failed", "exit_code":4, "pipeline_errors":[],
               "diagnostics":["MRV_DECODE_DIAG first_pixel frame=0 x=959 y=0 rgb=158,40,152 expected=red stride=5760",
                              "MRV_DECODE_DIAG pixel_counts mismatches=1080 near_boundary=1080 total=2073600",
                              "MRV_DECODE_DIAG failure stage=pixel frames_validated=0 expected=30",
                              "MRV_DECODE_DIAG caps_decoder=video/x-raw, format=(string)NV12, width=(int)1920"]}
        self.assertTrue(gate.known_edge_failure(row,1920,1080))
        for i, bad in [(0,row["diagnostics"][0].replace("x=959","x=958")),
                       (1,row["diagnostics"][1].replace("mismatches=1080","mismatches=1081")),
                       (2,row["diagnostics"][2].replace("stage=pixel","stage=pull")),
                       (3,row["diagnostics"][3].replace("NV12","RGB"))]:
            changed = {**row,"diagnostics":row["diagnostics"].copy()}
            changed["diagnostics"][i] = bad
            self.assertFalse(gate.known_edge_failure(changed,1920,1080))
        self.assertFalse(gate.known_edge_failure({**row,"pipeline_errors":["error"]},1920,1080))

    def test_incomplete_metrics_fail(self):
        row = {"status":"decoded","exit_code":0,"pipeline_errors":[],
               "metrics":{"width":1920,"height":1080,"frames":30,"validated_pixels":62208000}}
        self.assertTrue(gate.complete(row,1920,1080,30))
        row["metrics"]["frames"] = 29
        self.assertFalse(gate.complete(row,1920,1080,30))

if __name__ == "__main__":
    unittest.main()
