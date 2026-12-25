"""Test the worker's actual providers in an isolated process."""
import base64
import hashlib
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model_registry import runtime_path
from model_worker import load

# ONNX opset 11 test graph: add the 2x2 input to itself and insert a stem axis.
GRAPH = base64.b64decode(
    "CAg6iQEKGgoFYXVkaW8KBWF1ZGlvEgV0d2ljZSIDQWRkCiYKBXR3aWNlEgVzdGVtcyIJVW5z"
    "cXVlZXplKgsKBGF4ZXNAAaABBxIFcHJvYmVaGwoFYXVkaW8SEgoQCAESDAoCCAEKAggCCgII"
    "AmIfCgVzdGVtcxIWChQIARIQCgIIAQoCCAEKAggCCgIIAkIECgAQCw==")


def probe():
    import numpy as np
    checks = {}
    try:
        import onnxruntime as ort
        providers = ort.get_available_providers()
        reason = "Provider missing"
    except Exception as exc:
        providers = []
        reason = f"ONNX Runtime unavailable ({str(exc)[:120]})"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "check.onnx"
        path.write_bytes(GRAPH)
        record = dict(runtime=dict(input_name="audio", output_name="stems",
                                   stems=["test"], channels=2, chunk_size_samples=2),
                      artifacts=dict(sha256=dict(onnx=hashlib.sha256(GRAPH).hexdigest())))
        item = dict(id="runtime-check", record=record, path=path, stems=["test"])
        sample = np.array([[1,2],[3,4]], dtype="float32")
        for device, provider in [("cpu","CPUExecutionProvider"), ("dml","DmlExecutionProvider"),
                                 ("cuda","CUDAExecutionProvider"), ("shared",None)]:
            if provider and provider not in providers:
                checks[device] = reason
                continue
            if device == "shared" and checks.get("dml") == "Ready":
                continue
            try:
                if device == "shared":
                    runtime_path()
                result = load(item, device)(sample)
                if not np.array_equal(result[0], sample.T * 2):
                    raise RuntimeError("Unexpected runtime output")
                checks[device] = "Ready"
            except Exception as exc:
                checks[device] = str(exc)[:180] or "Initialization failed"
    return checks


if __name__ == "__main__":
    print(json.dumps(probe()), flush=True)
