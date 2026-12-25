# Local separation and cleanup research

Status — proposal, December 24, 2026. The desktop app still runs its existing waveform ONNX worker.

## What to try first

| Task | Input | Candidate | What to check |
| --- | --- | --- | --- |
| Acoustic and electric guitars | Full stereo mix | Installed MVSep Mega 53 | Select acoustic-guitar and electric-guitar. Exclude the overlapping guitar output when summing. |
| Lead and rhythm guitars | Isolated guitar bus | Experimental Mel-Band RoFormer by Dry Paint Dealer Undr | Compare estimated lead and the remaining guitar signal during simultaneous playing, trading roles and doubled rhythm parts. |
| Remove reverb | A single vocal or guitar stem | MDX23C-De-Reverb-aufr33-jarredou.ckpt with config_dereverb_mdx23c.yaml | Listen for dulled pick attacks, missing sustain and residual room tails. |
| Reduce echo or noise | An affected stem | Sucial De-Reverb-Echo V2 or aufr33 Denoise | Run one cleanup at a time. Preserve both versions for listening. |
| Split drums | Isolated drum bus | MDX23C DrumSep | Verify the advertised output names and alignment before publishing tracks. |

[Moises documents two guitar splits](https://moises.ai/newsroom/product-announcements/new-guitar-separation-models/). Instrument type and musical role are different targets. Neither promises persistent performer identity.

The [lead and rhythm model files](https://huggingface.co/dshdaaf/separation-models/tree/main/GUITAR/GUITAR-Mel-Roformer_lead_rhythm_by_Dry_Paint_Dealer_Undr) are a community backup. The YAML sets stereo 44.1 kHz, 132300 samples per chunk, one predicted stem and Lead as its target. Test subtraction on an aligned guitar stem before labeling a residual Rhythm. Subtracting lead from the full song would leave bass, drums and other instruments too. The checkpoint has not been run. Verify origin, weight license and compatibility before recommending installation.

## Worker proposal

1. Keep the current ONNX worker for installed models. Launch one optional Python 3.12 worker at a time from its own environment. Reuse the existing JSON pipe, cancellation, idle timeout and staged output contract. Keep both packages out of the mixer interpreter.
2. Evaluate [audio-separator 0.49.2](https://pypi.org/project/audio-separator/0.49.2/) with CUDA PyTorch for MDX23C and RoFormer. Verify FFmpeg, torch and the chosen runtime independently. The [package metadata](https://github.com/nomadkaraoke/python-audio-separator/blob/main/pyproject.toml) separates CPU, GPU and DirectML extras. The package is MIT licensed and requests UVR credit. Record model-specific terms separately.
3. Build the menu from reviewed local manifests. The [catalog](https://github.com/nomadkaraoke/python-audio-separator/blob/main/audio_separator/models.json) lists cleanup weights. The [loader](https://github.com/nomadkaraoke/python-audio-separator/blob/main/audio_separator/separator/separator.py) also consults download_checks.json and can fetch missing files. Pre-stage metadata, configs and weights during explicit setup. Verify a fresh process can run with networking disabled. Missing files should yield a setup message.
4. The lead checkpoint was absent from the bundled catalog inspected. Verify the complete installed list before deciding whether to use a direct [MSST inference adapter](https://github.com/ZFTurbo/Music-Source-Separation-Training) for checkpoint and YAML pairs. Avoid hardcoding a new backend per model.
5. Offer cleanup as a track action. Create a dry child, retain the input and keep any removed ambience muted. Avoid playing dry and ambience together by default. Reuse existing undo and project storage.

## Validation

The available embedded Python 3.12.10 has PyTorch 2.11.0+cu130 with sm_120 support. A CUDA tensor addition succeeded on the RTX 5080, driver 610.88. No audio-separator installation or FFmpeg executable on PATH was detected in this environment. This is a hardware smoke test only.

Before integration, compare the same short source and a full song. Record cold load, warm processing time, peak allocated VRAM, cancellation and memory release. Check for silent CPU fallback, shifts, normalization, clipping, exact output length and audible artifacts. Compare at matched loudness. Do not enable automatic cleanup on every split.
