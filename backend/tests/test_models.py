import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from model_registry import discover


class RegistryTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.local = Path(folder.name)
        self.shared = self.local / "shared"
        self.shared.mkdir()
        self.model = dict(model_id="new-model", artifacts=dict(
            release_asset_name="example.onnx", sha256=dict(onnx="a"*64)),
            runtime=dict(engine="onnxruntime", kind="waveform", input_name="audio",
                         output_name="stems", sample_rate_hz=44100, channels=2,
                         chunk_size_samples=131072, stems=["bass", dict(name="piano")]))

    def test_local_model_without_intersect(self):
        (self.local/"example.json").write_text(json.dumps(self.model))
        (self.local/"example.onnx").touch()
        items, warnings = discover(self.local, self.shared)
        self.assertEqual(warnings, [])
        self.assertEqual(items["new-model"]["stems"], ["bass", "piano"])
        self.assertEqual(items["new-model"]["source"], "Local")

    def test_missing_or_unsupported(self):
        self.model["runtime"]["kind"] = "spectral"
        (self.shared/"manifest.json").write_text(json.dumps(dict(models=[self.model])))
        self.assertEqual(discover(self.local, self.shared), ({}, []))
        (self.shared/"example.onnx").touch()
        items, warnings = discover(self.local, self.shared)
        self.assertFalse(items)
        self.assertTrue(warnings)

    def test_bad_paths_and_malformed_json(self):
        self.model["artifacts"]["release_asset_name"] = "../example.onnx"
        (self.shared/"bad.json").write_text("{")
        (self.shared/"manifest.json").write_text(json.dumps(dict(models=[self.model])))
        items, warnings = discover(self.local, self.shared)
        self.assertFalse(items)
        self.assertEqual(len(warnings), 2)
