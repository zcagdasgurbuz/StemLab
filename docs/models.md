# Local separation models

Open Models in the sidebar. Choose a model and device, then Load model. Only one model is held at a time. Cancel interrupts startup. Unload exits the worker and releases its ONNX session. Closing the panel leaves it loaded until you unload it or exit StemLab.

Loaded means session initialization completed. The first inference can allocate additional device memory and take longer. The monitor uses nvidia-smi and shows total usage on the first NVIDIA card, including other applications. It cannot attribute memory to a single job.

## Runtime choices

The Python worker uses the ONNX Runtime package in the active interpreter. The Windows requirements select onnxruntime-directml, which includes CPU support. Install a single ONNX Runtime variant in the project virtual environment. CUDA is an alternative if its provider and compatible NVIDIA libraries are installed.

If Python lacks DirectML, a separately labeled optional GPU choice uses the already installed Windows x64 DirectML bundle under INTERSECT. It calls ONNX Runtime C API 24 in the worker. The CPU and Python GPU paths do not load this bundle. If INTERSECT is removed, models and DLLs in its directories may also disappear.

## Discovery

StemLab reads the INTERSECT catalog under %APPDATA%\INTERSECT\models and the models folder under the selected StemLab library. No downloads happen during discovery. Refresh rescans these folders. Models absent from disk are skipped. The first installed entry for an ID wins, with INTERSECT entries scanned first.

For an independent model, place a trusted ONNX file and a JSON manifest in the local models folder. Use a unique ID. The manifest can be a single record or an INTERSECT-style object with a models array. Replace the example digest with the file's actual lowercase SHA-256 value and set all dimensions and names to match the export.

```json
{
  "model_id": "example-waveform",
  "name": "Example waveform separator",
  "artifacts": {
    "release_asset_name": "example.onnx",
    "sha256": {"onnx": "<64 lowercase hexadecimal characters>"}
  },
  "runtime": {
    "kind": "waveform",
    "engine": "onnxruntime",
    "sample_rate_hz": 44100,
    "channels": 2,
    "input_name": "audio",
    "output_name": "stems",
    "chunk_size_samples": 131072,
    "recommended_overlap_ratio": 0.5,
    "stems": ["vocals", "instrumental"]
  }
}
```

The supported contract uses stereo float32 input shaped [1, 2, frames] and output shaped [1, stem count, 2, frames]. A stem can also be an object with a name field. Spectrogram models, masks and PyTorch checkpoints require separate adapters. Only use trusted files. A matching checksum verifies the file against the manifest, not the origin of either.

This milestone handles discovery and session lifetime. Running separation from mixer tracks is a later step.
