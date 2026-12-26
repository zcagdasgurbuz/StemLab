import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from model_registry import discover, KNOWN_MODELS
from model_manager import ModelManager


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

    @patch("model_manager.sep.setup_runtime")
    @patch("model_manager.sep.probe")
    def test_setup_rechecks_and_protects_existing_runtime(self, probe, setup):
        manager = ModelManager(self.local)
        probe.return_value = {"torch-cpu": "CPU"}
        self.assertIn("CPU is ready", manager.setup_runtime("cuda"))
        self.assertFalse(manager.setting_up)
        with self.assertRaises(RuntimeError):
            manager.setup_runtime("cpu")
        setup.assert_called_once_with("cuda")

    @patch("model_manager.sep.setup_runtime")
    def test_failed_setup_releases_guard(self, setup):
        manager = ModelManager(self.local)
        setup.side_effect = RuntimeError("failed")
        with self.assertRaisesRegex(RuntimeError, "failed"):
            manager.setup_runtime("cpu")
        self.assertFalse(manager.setting_up)
        manager.worker = Mock()
        with self.assertRaisesRegex(RuntimeError, "Finish"):
            manager.setup_runtime("cuda")
        setup.assert_called_once()

    def test_idle_timeout_waits_for_completion_and_ignores_stale_timer(self):
        manager = ModelManager(self.local)
        manager.worker = Mock()
        manager.item = dict(id="model", stems=["bass"], record=self.model)
        manager.state = dict(status="Loaded", key="model", device="cpu")
        self.addCleanup(manager.stop)
        manager.set_idle(0)
        self.assertIsNone(manager._timer)
        manager.set_idle(5)
        previous = manager._timer
        self.assertEqual(previous.interval, 300)
        manager.submit("source", "output", ["bass"])
        self.assertIsNone(manager._timer)
        manager.set_idle(1)
        self.assertIsNone(manager._timer)
        manager.state["status"] = "Complete"
        manager.reset_job()
        with patch("model_manager.current_thread", return_value=previous):
            manager._expire()
        self.assertEqual(manager.status()["status"], "Loaded")
        timer = manager._timer
        self.assertEqual(timer.interval, 60)
        with patch("model_manager.current_thread", return_value=timer):
            manager._expire()
        self.assertEqual(manager.status()["status"], "Unloaded")
        self.assertIsNone(manager.worker)

    def test_only_stemlab_and_explicit_model_paths(self):
        filename = KNOWN_MODELS[0]["artifacts"]["release_asset_name"]
        external = self.local / "INTERSECT" / "models"
        external.mkdir(parents=True)
        (external / filename).touch()
        app = self.local / "application"
        app.mkdir()
        with patch.dict("os.environ", APPDATA=str(self.local)), patch("model_manager.APP_MODELS", app):
            manager = ModelManager(self.local)
            self.assertFalse(manager._discover()[0])
            (app / filename).touch()
            item = manager._discover()[0][KNOWN_MODELS[0]["model_id"]]
            self.assertEqual(item["path"], (app / filename).resolve())
            self.assertNotIn("shared", item["devices"])

    def test_local_model_without_intersect(self):
        (self.local/"example.json").write_text(json.dumps(self.model))
        (self.local/"example.onnx").touch()
        items, warnings = discover(self.local, extra=[self.shared])
        self.assertEqual(warnings, [])
        self.assertEqual(items["new-model"]["stems"], ["bass", "piano"])
        self.assertEqual(items["new-model"]["source"], "Local")

    def test_folders_survive_restart_and_removal_preserves_files(self):
        manager = ModelManager(self.local)
        folder = self.local / "user audio models"
        folder.mkdir()
        model = folder / "example.onnx"
        model.touch()
        (folder / "description.json").write_text(json.dumps(self.model))
        manager.folder(path=folder)
        manager.folder(path=folder)
        other = ModelManager(self.local)
        self.assertEqual(other.extra, [folder.resolve()])
        items, warnings = discover(manager.local, extra=other.extra)
        self.assertFalse(warnings)
        self.assertEqual(items["new-model"]["path"],model.resolve())
        other.folder(remove=0)
        self.assertEqual(ModelManager(self.local).extra, [])
        self.assertTrue(model.is_file())

    def test_known_download_needs_no_sidecar(self):
        record = KNOWN_MODELS[0]
        (self.local/record["artifacts"]["release_asset_name"]).touch()
        items, warnings = discover(self.local, extra=[self.shared])
        self.assertFalse(warnings)
        self.assertEqual(items[record["model_id"]]["source"], "Local")

    def test_unavailable_folder_and_unrecognized_file(self):
        (self.local/"unknown.onnx").touch()
        items, warnings = discover(self.local, extra=[self.local/"gone"])
        self.assertEqual(len(warnings),2)
        self.assertFalse(items)

    def test_missing_or_unsupported(self):
        self.model["runtime"]["kind"] = "spectral"
        (self.shared/"manifest.json").write_text(json.dumps(dict(models=[self.model])))
        self.assertEqual(discover(self.local, extra=[self.shared]), ({}, []))
        (self.shared/"example.onnx").touch()
        items, warnings = discover(self.local, extra=[self.shared])
        self.assertFalse(items)
        self.assertTrue(warnings)

    def test_bad_paths_and_malformed_json(self):
        self.model["artifacts"]["release_asset_name"] = "../example.onnx"
        (self.shared/"bad.json").write_text("{")
        (self.shared/"manifest.json").write_text(json.dumps(dict(models=[self.model])))
        items, warnings = discover(self.local, extra=[self.shared])
        self.assertFalse(items)
        self.assertEqual(len(warnings), 2)
