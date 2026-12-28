# Local audio processors

Open Models in the sidebar. Choose a model and device, then Load model. Only one model is held at a time. Cancel interrupts startup. Unload exits the worker and releases its ONNX session. Settings → Unload idle model after controls how long the worker stays loaded. The default is 10 minutes. Never disables automatic unloading. The timer starts after loading, after saving a split or when changing this preference while loaded. It stops during separation. Playback and browsing model options do not reset it.

Loaded means session initialization completed. The first inference can allocate additional device memory and take longer. The monitor uses nvidia-smi and shows total usage on the first NVIDIA card, including other applications. It cannot attribute memory to a single job.

## Which model should I choose?

For a full band, start with **BS RoFormer SW** if you have the [compatible ONNX file](#download-and-install). **HTDemucs 6s** is a six-stem alternative you can install directly from Browse.

| Goal | Select this source | Model | Outputs to keep |
| --- | --- | --- | --- |
| Split a song into four parts | Full mix | HTDemucs | Vocals, drums, bass and other |
| Get guitar or piano separately | Full mix | HTDemucs 6s or a local BS RoFormer SW file | Guitar, piano or all six parts |
| Make a backing track without vocals | Full mix | UVR Instrumental HQ 3 | Instrumental only |
| Separate a drum kit | Drums from a previous split | DrumSep | Kick, snare, toms, hi-hat (hh), ride or crash |
| Reduce room echo | Isolated stem | De-Reverb | Dry |
| Find a particular instrument | Full mix or a stem containing it | Local MVSep Mega 53 file | Start with one specific output such as harmonica or acoustic guitar |

In the mixer, select the source and click **Process**. Check the track name at the top. In **Installed**, choose the model and **Run on** device, then **Load model**. Select the outputs to keep and click **Process**. Filtering only hides names. Choose **None** first to clear all selections. The original stays in the project, muted.

Mega 53 starts with no outputs checked. It computes all 53 categories even if you save just one. Audition **guitar** and **acoustic guitar** separately before combining them. They may contain the same sound, and two nylon guitars can land in the same output.

### How does RoFormer compare with Demucs?

[MVSep's published results](https://mvsep.com/en/algorithms) give these signal-to-distortion ratios on its Multisong dataset. Higher scores indicate closer matches to the reference stems.

| Model | Vocals (dB) | Bass (dB) | Drums (dB) | Instrumental (dB) |
| --- | ---: | ---: | ---: | ---: |
| BS RoFormer SW | 11.30 | 14.62 | 14.11 | 17.50 |
| HTDemucs 6s | 8.17 | 11.42 | 10.59 | 14.48 |
| HTDemucs FT | 8.33 | 12.05 | 11.24 | 14.63 |

MVSep reports guitar and piano on separate leaderboards. Its Demucs table doesn't give matching figures for those instruments. These scores describe MVSep's runs. StemLab's ONNX conversion, processing settings and your recording can all affect what you hear.

## Which device should I choose?

| Model source | NVIDIA GPU | Other systems |
| --- | --- | --- |
| **Browse** downloads | In **Setup**, choose **NVIDIA GPU (CUDA) and CPU** and click **Install separator**. Select **GPU - PyTorch CUDA** when offered. | Install the CPU separator and choose **CPU - audio-separator**. Some models only offer CPU. |
| Local ONNX file in **Folders** | After installing the NVIDIA separator, choose **Install ONNX CUDA** in **Setup**. Select **GPU · CUDA** in **Installed**. | Use **GPU · DirectML** when available or **CPU**. Both are included in the Windows ZIP. |

If **Local ONNX support** already shows **CUDA**, skip the extra install. For Mega 53 on NVIDIA, prefer CUDA. If DirectML stalls on the first chunk, cancel and try CPU. To change devices after loading, choose **Unload** first. A CUDA option for the separator alone does not enable CUDA for local ONNX files.

## Download and install

1. For direct model downloads, open **Models > Browse**. For existing ONNX files, open **Models > Folders**.
2. StemLab includes local definitions for `bs_roformer_sw_6stem_dml.onnx` and `mvsep_mega_53.onnx`. The [BS RoFormer SW mirror](https://huggingface.co/Blakus/bs_roformer_sw_6stem) and [ZFTurbo's MVSep Mega 53 release](https://github.com/ZFTurbo/Music-Source-Separation-Training/releases/tag/v1.0.21) provide background on the models. Original training checkpoints require conversion. Renaming a checkpoint will not work.
3. Use **Open local models folder** and move the file there, or choose **Folders → Add folder** and select the directory containing the ONNX file. Prefer a dedicated model folder. Scanning excludes subdirectories.
4. Refresh, select a device, and click **Load model**. A checksum mismatch blocks loading. Check the release, filename and download completeness if that happens.

Additional directories are saved in model-folders.json in the library. Removing an entry stops scanning that location. Files remain in place. Unload before editing the list.

## Checking your setup

Open **Settings > Models > Check setup and manage models** or **Models > Setup**. Mixing and audio export work without model downloads. Local ONNX support and the separator are independent. A CPU is enough for either. A missing GPU provider does not prevent CPU processing.

Expand **Beat, chord and note analysis** to check installed files and find setup commands. These tools use the separator environment, but you do not need to download a separation model. Expand **Local ONNX models and devices** for provider details and manual installation. Use **Refresh** after adding files.

If a download stops, retry it in **Browse**. StemLab reuses complete files that pass the checksum check and restarts any incomplete file. If a model runs out of GPU memory, free memory or load it on CPU when available.

## Optional audio-separator worker

Open **Models > Setup**. If Browse downloads show CPU or CPU + CUDA, skip installation. Otherwise, install [uv](https://docs.astral.sh/uv/) if prompted and restart StemLab. Choose CPU or NVIDIA GPU and click **Install separator**. Leave the app running while it downloads packages. Setup verifies the environment before enabling model downloads. If setup fails, check `Cache/separator-setup.log` and select Refresh after fixing the problem.

For manual installation or to switch builds, close StemLab and run one of these commands in PowerShell from the repo root. The CUDA option targets an NVIDIA driver compatible with CUDA 13.0. It also provides CPU inference.

```powershell
.\Setup-Separator.ps1 -Device cuda
# For CPU only, use this instead
.\Setup-Separator.ps1 -Device cpu
```

This creates a private Python 3.12 environment in `Cache/separator-env`. The app probes that environment on first opening Models. If it is missing, the ONNX and WPE processors remain available. For MDX-Net models such as UVR Instrumental HQ 3, choose **GPU · CUDA** after setting up both the NVIDIA separator and **ONNX CUDA** in **Models > Setup**. Refresh the model list after installation. StemLab checks that the model session activates CUDA. If it fails, select **CPU - audio-separator** and load again.

1. Open **Models → Browse**. Search by task, architecture, or instrument.
2. Choose **Download**. The installer retrieves only the listed model files and supporting metadata. It verifies SHA-256 before publishing each file into `Cache/separator-models`, shared across projects in this checkout. Cancel stops the worker. Verified files are reused.
3. Select a track and choose **Process → Installed**. Load the model and choose outputs. Try HTDemucs 6s on a full mix, then DrumSep on its drums child. Use De-Reverb or DeNoise on an isolated track.
4. Unload before switching. Inference works offline. The worker reads the entire input into RAM, so very long recordings can require substantial memory. Inference progress is indeterminate.

**HTDemucs FT** uses four fine-tuned models for vocals, drums, bass and other. The download is about 321 MiB. Allow roughly four times the processing time of standard HTDemucs. Choose HTDemucs 6s if you need separate guitar and piano tracks.

The curated list in `backend/separator_models.json` uses [audio-separator 0.49.2](https://github.com/nomadkaraoke/python-audio-separator) and [UVR metadata](https://github.com/TRvlvr/application_data). Each entry lists the primary file first and pins all supporting files. Use the package's published SHA-256 values for weights and YAML. Review any upstream metadata changes before updating hashes. Output names are lowercase with spaces mapped to hyphens. Test a new entry against real audio before relying on it. Model licenses are separate from the runtime license.

## Runtime checks and installation

Opening Models or refreshing it while unloaded starts a short isolated ONNX calculation. Setup reports each tested provider. Ready confirms that the test ran. A real model can still fail for other reasons such as memory or unsupported operators. Missing optional providers can be ignored when your preferred one works.

For standalone CPU and Windows DirectML support, close StemLab, install [64-bit Python 3.12](https://www.python.org/downloads/windows/) and use PowerShell from the StemLab checkout with a clean project environment. Use a dedicated environment for the desktop app.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\StemLab.cmd
```

Recheck **Models → Setup**. For other environments see [ONNX Runtime installation](https://onnxruntime.ai/docs/install/) and [CUDA compatibility](https://onnxruntime.ai/docs/execution-providers/CUDA-ExecutionProvider.html).

## Runtime choices

The Python worker uses the ONNX Runtime package in the active interpreter. The Windows requirements select onnxruntime-directml, which includes CPU support. Install a single ONNX Runtime variant in the project virtual environment. For NVIDIA acceleration, install the NVIDIA GPU separator in **Models > Setup**, then choose **Install ONNX CUDA** in the same panel. Existing NVIDIA separator installations only need the second step. The optional Windows x64 Python 3.12 wheel (about 151 MiB) lives in `Cache/onnx-cuda`. Its worker reuses CUDA 13 and cuDNN 9 from the separator. It leaves the desktop and separator ONNX packages unchanged.

StemLab checks CUDA with a small inference before offering it first on compatible local models. DirectML and CPU remain selectable. If the check fails, see provider details under Setup, verify the NVIDIA driver and click Refresh. For MVSep Mega 53, prefer CUDA or CPU if DirectML is slow. All 53 outputs are computed even when you save just one.

## Discovery

StemLab checks the local library's models directory, then the models directory beside the launcher if present, then folders you add. The first matching model ID wins. Discovery is offline. The worker verifies the checksum on load.

For any other independent model, place a trusted ONNX file and a JSON manifest in the local models folder. Use a unique ID. The manifest can be a single record or an object with a models array. Replace the example digest with the file's actual lowercase SHA-256 value and set all dimensions and names to match the export.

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

### Catalog and parameters

Optional top-level metadata controls category, search, supported devices and initial output selection. For example, a single-output restoration model with a dry output could add the following field.

```json
"processing": {
  "category": "Restoration",
  "architecture": "Waveform ONNX",
  "description": "Reduces background noise.",
  "tags": ["cleanup", "denoise"],
  "defaults": ["dry"],
  "devices": ["cpu", "dml", "cuda"],
  "parameters": ["strength"]
}
```

The app filters devices by runtime availability. Omit devices to allow all four ONNX providers. The optional strength parameter blends the original with a single aligned output. Manifest values are data only. New categories and compatible models need no code changes.

### Tensor layouts

All ONNX adapters require one float32 input and output at 44.1 kHz. Set runtime.channels to 1 or 2. Mono networks run once per stereo channel. For waveform models the default input is [1, channels, frames] and output is [1, stem count, channels, frames]. A stem can also be an object with a name field.

- For a single waveform output with the same shape as the input, set runtime.output_layout to audio.
- For mono input and output shaped [1, frames], use mono.
- For experimental MDX complex spectrograms set runtime.kind to mdx. Supply fft_size, hop_length, frequency_bins and optional compensation in runtime. Use channels 2 and omit output_layout. The tensor layout is [1, 4, frequency_bins, chunk_size_samples / hop_length + 1] for both input and output. Channels are left real, left imaginary, right real and right imaginary. The adapter uses a centered periodic Hann window and clears the first three input bins. The first stem is the predicted waveform. An optional second stem is the input minus that prediction. Check model-specific scaling and listen before relying on this output. Tested with identity graphs only.
- Arbitrary masks, other sample rates and PyTorch checkpoints need additional adapters. Only install trusted models. A checksum verifies file integrity against its manifest.

### Built-in restoration

Weighted prediction error runs on CPU using NumPy and SciPy. No model file or ONNX provider is required. The delayed stereo predictor estimates late reflections in each frequency band. The output uses an attenuation mask and retains the original phase. Prediction delay ranges from 2 to 8 hops of 512 samples. Start with the default 3 hops and 25% strength. Sustained notes may be attenuated. This is an experimental cleanup effect.

## Separating a track

Select a track and click Process in the toolbar or track menu. Search by name, task or instrument. Unload the active model to change model or device. Load a model, choose outputs and click Process. For large models, choose only the outputs you need. Selection limits disk and mixer memory usage. Inference still computes every output.

The worker reads the original track before mixer controls, converts to stereo 44.1 kHz and uses 50% overlap with a periodic Hann window. Each selected output becomes an aligned float WAV in the local library. Once all outputs are saved, the source is marked Source and muted. Its new stems start unmuted with its gain, pan and solo settings. Other tracks keep their settings. If another track is soloed, clear solo to hear the new stems. Overlapping outputs can increase the level. Select just the stems you want to hear together. The project records input and output track IDs, model checksum and inference settings.

You can mix while processing. Finish or cancel before switching projects. Cancel discards staged outputs and unloads the model. Successful jobs leave it loaded for reuse.
