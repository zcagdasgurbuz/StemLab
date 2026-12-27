import hashlib
import io
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import separator_catalog as catalog
from separator_worker import process


class SeparatorTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.enterContext(patch.object(catalog, "FOLDER", self.folder))

    @patch("subprocess.run")
    @patch.object(catalog, "setup_tools", return_value=dict(uv=False, powershell=True, script=True))
    def test_setup_validation(self, tools, run):
        with self.assertRaises(ValueError):
            catalog.setup_runtime("invalid")
        with self.assertRaisesRegex(RuntimeError, "uv"):
            catalog.setup_runtime("cpu")
        run.assert_not_called()

    def test_mdx_cuda_requires_both_runtimes(self):
        devices = ["torch-gpu", "torch-cpu"]
        for key, spec in catalog.MODELS.items():
            offered = catalog.entry(key, devices, onnx_cuda=True)["devices"]
            if spec["architecture"] == "MDX-Net":
                self.assertEqual(offered, ["cuda", "torch-cpu"])
                self.assertEqual(catalog.entry(key, devices)["devices"], ["torch-cpu"])
                self.assertEqual(catalog.entry(key, ["torch-cpu"], True)["devices"], ["torch-cpu"])
            else:
                self.assertEqual(offered, devices)
        self.assertIn("--onnx-cuda", catalog.command("sep.inst", "cuda"))
        self.assertNotIn("--onnx-cuda", catalog.command("sep.inst", "torch-cpu"))

    def test_catalog(self):
        for key, spec in catalog.MODELS.items():
            item = catalog.entry(key, ["torch-gpu", "torch-cpu"])
            self.assertFalse(item["size"])
            self.assertTrue(set(item["defaults"]) <= set(item["stems"]))
            self.assertEqual("torch-gpu" in item["devices"], spec["architecture"] != "MDX-Net")
            for name, digest in spec["files"].items():
                self.assertEqual(name, Path(name).name)
                self.assertRegex(digest, r"^[a-f0-9]{64}$")

    @patch("urllib.request.urlopen")
    def test_atomic_download_and_reuse(self, request):
        spec = {"files": {"model": hashlib.sha256(b"weights").hexdigest()}}
        path = self.folder / "model"
        path.write_bytes(b"old")
        def response(data):
            stream = io.BytesIO(data)
            stream.headers = {"Content-Length": len(data)}
            return stream
        request.side_effect = [response(b"bad"), response(b"weights")]
        progress = []
        def report(**state):
            progress.append(state)
        with self.assertRaisesRegex(ValueError, "Checksum"):
            catalog.install(spec, report)
        self.assertEqual(path.read_bytes(), b"old")
        self.assertFalse(list(self.folder.glob("*.part")))
        catalog.install(spec, report)
        catalog.install(spec, report)
        self.assertEqual(path.read_bytes(), b"weights")
        self.assertEqual(request.call_count, 2)
        self.assertEqual(progress[-1]["done"], 7)

    @patch("urllib.request.urlopen")
    def test_reliability_interrupted_download_reuses_first_file(self, request):
        spec = {"files": {name: hashlib.sha256(data).hexdigest()
                          for name, data in [("one", b"1"), ("two", b"2")]}}
        def stream(data):
            response = io.BytesIO(data)
            response.headers = {}
            return response
        request.side_effect = [stream(b"1"), TimeoutError(), stream(b"2")]
        with self.assertRaises(TimeoutError):
            catalog.install(spec, lambda **kw: None)
        self.assertFalse(list(self.folder.glob("*.part")))
        catalog.install(spec, lambda **kw: None)
        self.assertEqual(request.call_count, 3)
        self.assertEqual((self.folder / "two").read_bytes(), b"2")

    @patch("separator_worker.send")
    def test_preserve_tail_and_selection_order(self, send):
        path = self.folder / "source"
        data = np.zeros((3017, 2), dtype="float32")
        data[-1] = [0.1, -0.1]
        sf.write(path, data, 44100, format="WAV", subtype="FLOAT")

        class Fake:
            def separate_numpy(self, samples, rate):
                frames = samples[:len(samples)//512*512]
                return {"Noise": frames, "No Noise": -frames}

        job = dict(source=path, destination=self.folder, names=["no-noise", "noise"])
        process(Fake(), job)
        send.assert_called_once_with(frames=len(data))
        for index, expected in enumerate([-data, data]):
            result, rate = sf.read(self.folder / f"{index}.wav")
            self.assertEqual(rate, 44100)
            np.testing.assert_array_equal(result, expected)
