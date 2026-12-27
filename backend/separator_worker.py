"""Private process for audio-separator. Only the install command downloads data."""
import json
import logging
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from separator_catalog import MODELS, FOLDER, install, verify


def send(**data):
    print(json.dumps(data), file=sys.__stdout__, flush=True)


def load(spec, device):
    if device == "torch-cpu":
        os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
    os.environ.pop("AUDIO_SEPARATOR_MODEL_DIR", None)
    for name, digest in spec["files"].items():
        verify(FOLDER / name, digest)

    from audio_separator.separator import Separator

    class LocalSeparator(Separator):
        def check_ffmpeg_installed(self):
            # The numpy API never uses external decoders.
            pass

        def download_model_files(self, model_filename):
            arch = {"Demucs": "Demucs", "MDX-Net": "MDX", "VR": "VR"}.get(spec["architecture"], "MDXC")
            config = next((str(FOLDER / f) for f in spec["files"] if f.endswith(".yaml")), None)
            self.model_friendly_name = spec["name"]
            return model_filename, arch, spec["name"], str(FOLDER / model_filename), config

        def download_file_if_not_exists(self, url, output_path, verify_checksum=False):
            if Path(output_path).name not in spec["files"] or not Path(output_path).is_file():
                raise RuntimeError("Missing offline model data. Reinstall the model.")

    model = LocalSeparator(model_file_dir=str(FOLDER), output_dir=str(FOLDER),
                           log_level=logging.ERROR, use_soundfile=True, normalization_threshold=1.0)
    if model.torch_device.type != ("cuda" if device in ("torch-gpu", "cuda") else "cpu"):
        raise RuntimeError("Selected device unavailable. Check the separator environment.")
    filename = next(iter(spec["files"]))
    if device == "cuda":
        # audio-separator hides its ORT session inside a closure and only
        # logs a warning on CPU fallback. Verify it during model creation.
        from unittest.mock import patch
        import onnxruntime as ort
        create = ort.InferenceSession
        verified = False

        def checked_session(*args, **kwargs):
            nonlocal verified
            session = create(*args, **kwargs)
            if session.get_providers()[:1] != ["CUDAExecutionProvider"]:
                raise RuntimeError("MDX-Net could not activate ONNX CUDA. Choose CPU or check Setup.")
            session.disable_fallback()
            verified = True
            return session

        with patch.object(ort, "InferenceSession", checked_session):
            model.load_model(filename)
        if not verified:
            raise RuntimeError("No MDX-Net CUDA session was created. Choose CPU.")
    else:
        model.load_model(filename)
    return model


def process(model, job):
    from mixer import Track, RATE
    import numpy as np
    import soundfile as sf

    audio = Track.read(job["source"]).samples
    # Spectral models can round down to a complete hop. Pad the input
    # so the final real samples are processed, then discard the guard.
    padded = np.pad(audio, ((0, 2048), (0, 0)))
    outputs = model.separate_numpy(padded, RATE)
    stems = {name.lower().replace(" ", "-"): data for name, data in outputs.items()}
    for i, name in enumerate(job["names"]):
        if name not in stems:
            raise ValueError(f"Missing {name}. Model returned {', '.join(stems)}.")
        data = stems[name][:len(audio)]
        if data.shape != audio.shape or not np.isfinite(data).all():
            raise ValueError(f"Invalid output {name} with shape {data.shape}, expected {audio.shape}.")
        sf.write(Path(job["destination"]) / f"{i}.wav", data, RATE, subtype="FLOAT")
    send(frames=len(audio))


def main(key, action):
    if action == "probe":
        import torch
        from audio_separator.separator import Separator
        devices = {}
        if torch.cuda.is_available():
            devices["torch-gpu"] = "GPU - PyTorch CUDA"
        devices["torch-cpu"] = "CPU - audio-separator"
        send(devices=devices)
    elif action == "install":
        install(MODELS[key], send)
        send(installed=True)
    else:
        model = load(MODELS[key], action)
        send(ready=True)
        for line in sys.stdin:
            process(model, json.loads(line))


if __name__ == "__main__":
    sys.stdout = sys.stderr
    try:
        if sys.argv[1:2] == ["--onnx-cuda"]:
            from model_worker import enable_cuda
            enable_cuda()
            del sys.argv[1]
        main(*sys.argv[1:])
    except Exception as exc:
        send(error=str(exc) or type(exc).__name__)
        raise
