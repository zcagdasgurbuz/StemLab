# Acknowledgments

StemLab is built on work by musicians, researchers, and open-source developers. Thank you to everyone who made these tools and models available.

The [MIT license](LICENSE) covers StemLab's original code and documentation. Third-party software, model weights, and recordings have their own terms. This source repository includes model definitions and setup scripts. The weights are downloaded or supplied separately.

## Separation and restoration

- [Ultimate Vocal Remover](https://github.com/Anjok07/ultimatevocalremovergui) by Anjok07 and the UVR developers, including DilanBoskan, for their work on source separation and the UVR models. StemLab uses [UVR model metadata](https://github.com/TRvlvr/application_data) through its optional separation workflow.
- [python-audio-separator](https://github.com/nomadkaraoke/python-audio-separator) by Nomad Karaoke and contributors for the Python interface and model distribution used by Browse.
- [Demucs](https://github.com/facebookresearch/demucs) by the Meta research team and contributors for HTDemucs and HTDemucs 6s.
- aufr33 and jarredou for the De-Reverb and DrumSep models, and aufr33 for DeNoise. See the [model definitions](backend/separator_models.json) for the files used by StemLab.

### ONNX model credits

The [local ONNX definitions](backend/onnx_models.json) describe two specific exports. Credit for the underlying models goes to their authors. The conversion project is acknowledged here for provenance. StemLab uses its own ONNX Runtime installation and reads the files locally.

| Model | Author and upstream notice |
| --- | --- |
| [BS RoFormer SW, six stems](https://huggingface.co/Blakus/bs_roformer_sw_6stem) | Copyright (c) jarredou. The linked checkpoint is a mirror maintained by Blakus. |
| [MVSep Mega 53](https://github.com/ZFTurbo/Music-Source-Separation-Training/releases/tag/v1.0.21) | Copyright (c) 2024 Roman Solovyev (ZFTurbo) |

The ONNX conversions and corresponding export metadata come from [intersect-stem-models](https://github.com/tucktuckg00se/intersect-stem-models), Copyright (c) 2026 Tucker. See its [MIT license](https://github.com/tucktuckg00se/intersect-stem-models/blob/main/LICENSE) and [model-specific notices](https://github.com/tucktuckg00se/intersect-stem-models/blob/main/THIRD_PARTY_LICENSES.txt). The MIT terms below apply to the credited MIT material.

## Analysis and transcription

| Feature | Projects |
| --- | --- |
| Beat and downbeat detection | [Beat This!](https://github.com/CPJKU/beat_this) |
| Chord recognition | [ChordMini](https://github.com/ptnghia-j/ChordMini) |
| Polyphonic transcription | [MuScriptor](https://huggingface.co/MuScriptor) |
| Vocal transcription | [SOME](https://github.com/openvpi/SOME) and [RMVPE](https://github.com/yxlllc/RMVPE) |
| Drum transcription | [ADTOF PyTorch](https://github.com/xavriley/ADTOF-pytorch) |
| Guitar Pro export and score validation | [PyGuitarPro](https://github.com/Perlence/PyGuitarPro) and [alphaTab](https://www.alphatab.net/) |

**Check the terms for each model before using it.** In particular, MuScriptor [Medium](https://huggingface.co/MuScriptor/muscriptor-medium) and [Large](https://huggingface.co/MuScriptor/muscriptor-large) list [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). The [SOME baseline model files](https://github.com/openvpi/SOME/releases/tag/v1.0.0-baseline) use [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/). Both licenses have noncommercial restrictions.

## Audio and desktop tools

- [Signalsmith Stretch](https://github.com/Signalsmith-Audio/signalsmith-stretch) through [python-stretch](https://pypi.org/project/python-stretch/) for pitch shifting.
- [PyAV](https://pyav.org/) and [FFmpeg](https://ffmpeg.org/) for local MP4 and M4A audio decoding.
- [SoundFile](https://github.com/bastibe/python-soundfile) and [libsndfile](https://libsndfile.github.io/libsndfile/) for audio files, and [sounddevice](https://python-sounddevice.readthedocs.io/) and [PortAudio](https://www.portaudio.com/) for playback.
- [NumPy](https://numpy.org/) and [SciPy](https://scipy.org/) for signal processing, and [ONNX Runtime](https://onnxruntime.ai/) and [PyTorch](https://pytorch.org/) for inference.
- [pywebview](https://pywebview.flowrl.com/) and [WebView2](https://developer.microsoft.com/microsoft-edge/webview2/) for the desktop interface, [Node.js](https://nodejs.org/) for the TypeScript build, and [uv](https://docs.astral.sh/uv/) for optional environments.

See [requirements.txt](requirements.txt) and the [model setup guide](docs/models.md) for installation details.

## MIT terms for the credited ONNX material

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
