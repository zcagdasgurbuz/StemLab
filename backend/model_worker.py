"""Keep a single model session alive until the desktop closes the pipe."""
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from model_registry import discover
from processors import BUILTIN, WPE_ID, options, shapes, adapt, wpe


def enable_cuda():
    """Use the isolated GPU wheel only inside the dedicated separator subprocess."""
    import os
    packages = Path(__file__).resolve().parents[1] / "Cache/onnx-cuda"
    lib = Path(sys.prefix) / "Lib/site-packages/torch/lib"
    if not (lib / "cudart64_13.dll").is_file() or not (packages / "onnxruntime").is_dir():
        raise RuntimeError("Install NVIDIA separator and ONNX CUDA in Models > Setup.")
    sys.path.insert(0, str(packages))
    os.environ["PATH"] = str(lib) + os.pathsep + os.environ.get("PATH", "")
    # Retain the directory handle for delayed DLL loads throughout inference.
    global _dll_directory
    _dll_directory = os.add_dll_directory(str(lib))
    import onnxruntime as ort
    if not Path(ort.__file__).resolve().is_relative_to(packages):
        raise RuntimeError("Unexpected ONNX Runtime. Repair ONNX CUDA in Models > Setup.")
    ort.preload_dlls(directory=str(lib))


def load(item, device):
    rt = item["record"]["runtime"]
    count = len(item["stems"])
    if item["id"] == WPE_ID:
        return None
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
    providers = [provider]
    if device == "cuda" and item["id"] == "mvsep-mega-53":
        # Tested with Mega 53. Keep full FP32 and avoid exhaustive convolution tuning.
        options.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_BASIC
        providers = [(provider, {"use_tf32": "0", "cudnn_conv_algo_search": "HEURISTIC"})]
    session = ort.InferenceSession(str(item["path"]), sess_options=options, providers=providers)
    session.disable_fallback()
    if session.get_providers()[0] != provider:
        raise RuntimeError("The selected device failed to initialize.")
    ins, outs = shapes(rt, count)
    for nodes, name, expected in [
        (session.get_inputs(), rt["input_name"], ins),
        (session.get_outputs(), rt["output_name"], outs),
    ]:
        if len(nodes) != 1 or nodes[0].name != name or nodes[0].type != "tensor(float)" or (
            len(nodes[0].shape) != len(expected) or any(
                isinstance(a,int) and a != b for a,b in zip(nodes[0].shape, expected))):
            raise ValueError("ONNX inputs or outputs differ from the manifest.")

    def run(x):
        return session.run([rt["output_name"]], {rt["input_name"]: x})[0]
    return adapt(run, rt, count)


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["--onnx-cuda"]:
            enable_cuda()
            del sys.argv[1]
        folder, key, device = sys.argv[1:]
        item = BUILTIN if key == WPE_ID else discover(Path(folder))[0][key]
        if key == WPE_ID:
            import os
            os.environ["OPENBLAS_NUM_THREADS"] = "1"
            os.environ["MKL_NUM_THREADS"] = "1"
        infer = load(item, device)
        from separation import separate
        print(json.dumps({"ready": True}), flush=True)

        def progress(done, total):
            print(json.dumps(dict(done=done, total=total)), flush=True)

        for line in sys.stdin:
            job = json.loads(line)
            params = options(item, job.get("params", {}))
            process = (lambda chunk: wpe(chunk, params["delay"])) if key == WPE_ID else infer
            frames = separate(process, item, job["source"], job["destination"], job["names"],
                              progress, params.get("strength", 100))
            print(json.dumps(dict(frames=frames)), flush=True)
    except Exception as exc:
        print(json.dumps({"error": str(exc)[:300]}), flush=True)
        sys.exit(1)
