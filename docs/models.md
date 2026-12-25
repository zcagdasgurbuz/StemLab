# Local separation models

Open Models in the sidebar. Choose a model and device, then Load model. Only one model is held at a time. Cancel interrupts startup. Unload exits the worker and releases its ONNX session. Settings → Unload idle model after controls how long the worker stays loaded. The default is 10 minutes. Never disables automatic unloading. The timer starts after loading, after saving a split or when changing this preference while loaded. It stops during separation. Playback and browsing model options do not reset it.

Loaded means session initialization completed. The first inference can allocate additional device memory and take longer. The monitor uses nvidia-smi and shows total usage on the first NVIDIA card, including other applications. It cannot attribute memory to a single job.

## Download and install

1. Open **Models → Setup → Browse model releases** to visit the [INTERSECT model releases](https://github.com/tucktuckg00se/intersect-stem-models/releases). Already installed models are available in Models.
2. For BS RoFormer SW choose `bs_roformer_sw_6stem_dml.onnx` from v0.2.2. For MVSep Mega 53 choose `mvsep_mega_53.onnx` from v0.2.0. Keep the exact filename. These two releases have built-in metadata. Other downloads may require a manifest or unsupported preprocessing.
3. Use **Open local models folder** and move the file there, or choose **Folders → Add folder** and select the directory containing the ONNX file. Prefer a dedicated model folder. Scanning excludes subdirectories.
4. Refresh, select a device, and click **Load model**. A checksum mismatch blocks loading. Check the release, filename and download completeness if that happens.

Additional directories are saved in model-folders.json in the library. Removing an entry stops scanning that location. Files remain in place. Unload before editing the list.

## Runtime checks and installation

Opening Models or refreshing it while unloaded starts a short isolated ONNX calculation. Setup reports each tested provider. Ready confirms that the test ran. A real model can still fail for other reasons such as memory or unsupported operators. Missing optional providers can be ignored when your preferred one works.

For standalone CPU and Windows DirectML support, close StemLab, install [64-bit Python 3.12](https://www.python.org/downloads/windows/) and use PowerShell from the StemLab checkout with a clean project environment. Keep the existing ComfyUI environment separate.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\StemLab.cmd
```

Recheck **Models → Setup**. For other environments see [ONNX Runtime installation](https://onnxruntime.ai/docs/install/) and [CUDA compatibility](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html).

## Runtime choices

The Python worker uses the ONNX Runtime package in the active interpreter. The Windows requirements select onnxruntime-directml, which includes CPU support. Install a single ONNX Runtime variant in the project virtual environment. CUDA is an alternative if its provider and compatible NVIDIA libraries are installed.

If Python lacks DirectML, a separately labeled optional GPU choice uses the already installed Windows x64 DirectML bundle under INTERSECT. It calls ONNX Runtime C API 24 in the worker. The CPU and Python GPU paths do not load this bundle. If INTERSECT is removed, models and DLLs in its directories may also disappear.

## Discovery

StemLab reads the INTERSECT catalog under %APPDATA%\INTERSECT\models and the models folder under the selected StemLab library, followed by any additional folders. No downloads happen during discovery. Refresh rescans these folders. Models absent from disk are skipped. The first installed entry for an ID wins, with INTERSECT entries scanned first.

For any other independent model, place a trusted ONNX file and a JSON manifest in the local models folder. Use a unique ID. The manifest can be a single record or an INTERSECT-style object with a models array. Replace the example digest with the file's actual lowercase SHA-256 value and set all dimensions and names to match the export.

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

## Separating a track

Select a track and click Separate in the toolbar, or choose Separate from the track menu. Search installed models by name or instrument. Unload the active model to change model or device. Load a model, choose outputs and click Separate. For large models, choose only the outputs you need. Selection limits disk and mixer memory usage. Inference still computes every output.

The worker reads the original track before mixer controls, converts to stereo 44.1 kHz and uses 50% overlap with a periodic Hann window. Each selected output becomes an aligned float WAV in the local library. Once all outputs are saved, the source is marked Source and muted. Its new stems start unmuted with its gain, pan and solo settings. Other tracks keep their settings. If another track is soloed, clear solo to hear the new stems. Overlapping outputs can increase the level. Select just the stems you want to hear together. The project records input and output track IDs, model checksum and inference settings.

You can mix while processing. Finish or cancel before switching projects. Cancel discards staged outputs and unloads the model. Successful jobs leave it loaded for reuse.
