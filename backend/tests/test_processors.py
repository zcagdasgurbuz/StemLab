import json
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from processors import BUILTIN, adapt, options, shapes, wpe
from model_registry import discover


class ProcessorTest(unittest.TestCase):
    def test_custom_manifest_and_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"clean.onnx").touch()
            record = dict(model_id="local.dry", processing=dict(
                category="Restoration", tags=["room"], parameters=["strength"]),
                artifacts=dict(release_asset_name="clean.onnx", sha256=dict(onnx="a"*64)),
                runtime=dict(engine="onnxruntime", kind="waveform", channels=1, sample_rate_hz=44100,
                             input_name="x", output_name="y", stems=["dry"],
                             output_layout="mono", chunk_size_samples=1024))
            path = root/"clean.json"
            path.write_text(json.dumps(record))
            items, warnings = discover(root, root/"empty")
            self.assertFalse(warnings)
            item = items["local.dry"]
            self.assertEqual(item["category"], "Restoration")
            self.assertEqual(options(item, {}), {"strength": 100})
            self.assertEqual(options(BUILTIN, {}), {"strength": 25, "delay": 3})
            for params in ({"delay": 1}, {"strength": 101}, {"strength": False}, {"other": 2}):
                with self.assertRaises(ValueError):
                    options(BUILTIN, params)
            record["processing"]["parameters"] = ["unrecognized"]
            path.write_text(json.dumps(record))
            self.assertFalse(discover(root, root/"empty")[0])

    def test_channel_mapping_with_reused_buffers(self):
        audio = np.arange(32, dtype="float32").reshape(16, 2)
        for channels, layout in [(1,"mono"), (1,"audio"), (2,"audio"), (1,"stems"), (2,"stems")]:
            rt = dict(channels=channels, output_layout=layout, chunk_size_samples=16)
            ins, outs = shapes(rt, 1)
            buf = np.empty(outs, dtype="float32")

            def run(x):
                self.assertEqual(x.shape, ins)
                buf[:] = x.reshape(outs)
                return buf
            np.testing.assert_array_equal(adapt(run, rt, 1)(audio)[0], audio.T)

    def test_mdx_identity_and_residual(self):
        rt = dict(kind="mdx", channels=2, fft_size=512, hop_length=128, frequency_bins=257,
                  chunk_size_samples=8192)
        data = np.zeros((8192, 2), dtype="float32")
        data[1234, 0] = 1
        data[6987, 1] = -.5

        def run(x):
            self.assertEqual(x.shape, (1, 4, 257, 65))
            self.assertFalse(x[:, :, :3].any())
            return x
        primary, residual = adapt(run, rt, 2)(data)
        np.testing.assert_allclose(primary+residual, data.T, atol=1e-6)
        np.testing.assert_array_equal(abs(primary).argmax(axis=1), [1234, 6987])
        self.assertGreater(primary[0,1234], .95)
        with self.assertRaises(ValueError):
            shapes(dict(rt, hop_length=0), 2)

    def test_wpe_silence_and_transients(self):
        data = np.zeros((16384, 2), dtype="float32")
        self.assertFalse(wpe(data, 3).any())
        data[11001] = [1, -.5]
        out = wpe(data, 3)[0]
        self.assertTrue(np.isfinite(out).all())
        np.testing.assert_allclose(out, data.T, atol=1e-5)
