"""Keep a single model session alive until the desktop closes the pipe."""
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model_registry import discover, runtime_path


def load(item, device):
    if device == "shared":
        from onnx_engine import engine
        return engine(item["record"], True, runtime_path(), item["path"])

    import onnxruntime as ort
    provider = {"cpu": "CPUExecutionProvider", "dml": "DmlExecutionProvider",
                "cuda": "CUDAExecutionProvider"}[device]
    if provider not in ort.get_available_providers():
        raise RuntimeError(f"{provider} unavailable in the current Python environment")
    with item["path"].open("rb") as f:
        actual = hashlib.file_digest(f, "sha256").hexdigest()
    if actual != item["record"]["artifacts"]["sha256"]["onnx"]:
        raise RuntimeError("Model checksum mismatch")
    options = ort.SessionOptions()
    options.intra_op_num_threads = 4
    options.enable_mem_pattern = False
    options.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
    session = ort.InferenceSession(str(item["path"]), sess_options=options, providers=[provider])
    session.disable_fallback()
    if session.get_providers()[0] != provider:
        raise RuntimeError("The selected device failed to initialize.")
    rt = item["record"]["runtime"]
    for nodes, name, expected in [
        (session.get_inputs(), rt["input_name"], [1, 2, rt["chunk_size_samples"]]),
        (session.get_outputs(), rt["output_name"], [1, len(item["stems"]), 2, rt["chunk_size_samples"]]),
    ]:
        if len(nodes) != 1 or nodes[0].name != name or nodes[0].type != "tensor(float)" or (
            len(nodes[0].shape) != len(expected) or any(
                isinstance(a,int) and a != b for a,b in zip(nodes[0].shape, expected))):
            raise ValueError("ONNX inputs or outputs differ from the manifest.")

    def infer(chunk):
        return session.run([rt["output_name"]], {rt["input_name"]: chunk.T[None]})[0][0]
    return infer


if __name__ == "__main__":
    try:
        folder, key, device = sys.argv[1:]
        item = discover(Path(folder), shared=Path(folder))[0][key]
        infer = load(item, device)
        from separation import separate
        print(json.dumps({"ready": True}), flush=True)

        def progress(done, total):
            print(json.dumps(dict(done=done, total=total)), flush=True)

        for line in sys.stdin:
            job = json.loads(line)
            frames = separate(infer, item, job["source"], job["destination"], job["names"], progress)
            print(json.dumps(dict(frames=frames)), flush=True)
    except Exception as exc:
        print(json.dumps({"error": str(exc)[:300]}), flush=True)
        sys.exit(1)
