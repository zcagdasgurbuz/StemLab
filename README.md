<p align="center">
  <img src="frontend/StemLab.svg" width="80" alt="">
</p>

<h1 align="center">StemLab</h1>

<p align="center">
  <strong>Separate a song, mix the parts, and work out what’s being played.</strong><br>
  A local audio workspace for Windows.
</p>

<p align="center">
  <a href="#getting-started">Get started</a> ·
  <a href="docs/models.md">Model setup</a> ·
  <a href="docs/user-guide.md">User guide</a> ·
  <a href="#contributing">Contribute</a> &middot;
  <a href="#license">MIT license</a>
</p>

![StemLab mixer showing a muted full mix, four instrument and vocal stems, and a chord timeline](docs/images/mixer.png)

*The StemLab mixer with simulated demo data.*

I built StemLab to learn songs by ear. I wanted to solo the guitar, hear it against the bass, then mute it and play along. Sometimes the part I wanted was split across two stems, so I added a way to move just those sections while keeping everything in time.

> [!NOTE]
> I built this in a short time with help from ChatGPT and Codex. It’s still a work in progress. You may run into bugs, unfinished features, or rough edges. Keep a backup of recordings you care about. If you’d like to help, [pull requests are welcome](#contributing).

## What you can do

- **Separate and refine.** Split a recording into stems, then run another model on a single part. For example, isolate the drums and split them into individual kit pieces.
- **Mix and edit.** Solo, mute, pan, and adjust levels on a shared timeline. Move a passage to another track or combine sections into a new one.
- **Make a backing track.** Mute the part you want to play, shift the pitch to match your tuning, and start with a tempo-based count-in.
- **Study the music.** Estimate tempo, key, chords, and notes. Follow playback through a beat-by-beat sheet and correct the timing by hand.
- **Take your work with you.** Export WAV, FLAC, MP3, or an editable multitrack Guitar Pro 5 score. Move the whole `.stemlab` folder to keep the audio, mix, and analysis together.

Audio processing runs on your computer. Installing dependencies and downloading models requires internet access. You can mix existing stems without installing any AI models.

## Getting started

**Windows x64 application ZIP** — If you have a built StemLab archive, extract the entire folder and open **StemLab.exe**. The [Windows build guide](docs/windows.md) covers requirements, troubleshooting and packaging.

**Running from source**

You’ll need 64-bit Python 3.12, Node.js 24, and the Microsoft Edge WebView2 Runtime. Download the repository as a ZIP and extract it, or clone it with Git.

Run these commands in PowerShell from the StemLab folder.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\StemLab.cmd
```

For a launcher without a terminal window, run `.\Build-Launcher.ps1` once, then open `StemLab.exe`. The launcher still uses the dependencies above.

### Your first mix

**Already have stems?** Choose **Open folder** on the welcome screen and select a folder of audio files. They’ll start together at the beginning of the timeline.

**Starting with a song?**

1. Choose **New project**, then **Add track** to bring in the recording.
2. Open **Models → Setup**. Follow the prompts for model downloads, or add a compatible ONNX folder under **Folders**.
3. In **Browse**, download **HTDemucs** for a four-part split. Skip this step if you already have a separation model.
4. Select the recording, choose **Process**, load the model, and pick the parts you want. StemLab mutes the original so you can hear the new stems together.

**Choosing a device?** For Browse models, select **GPU - PyTorch CUDA** when available or use CPU. For local ONNX files on NVIDIA, install the NVIDIA separator followed by **Install ONNX CUDA** in **Models → Setup**, then choose **GPU · CUDA**. DirectML and CPU are included for local ONNX models. See [which model and outputs to choose](docs/models.md#which-model-should-i-choose) for guitar, backing tracks, drums and Mega 53.

For transcription, run **Analyze → Notes** on an isolated part before choosing **Export → Guitar Pro (.gp5)**. Treat the result as a starting point. Check the rhythm, pitches, and fingerings by ear, especially in dense passages.

## Documentation

| Guide | What’s inside |
| --- | --- |
| [User guide](docs/user-guide.md) | Playback, project folders, editing, undo, and export |
| [Models and devices](docs/models.md) | CPU and GPU setup, local ONNX files, and model downloads |
| [Music analysis](docs/user-guide.md#analyze-in-the-mixer) | Beat grids, chord sheets, and optional transcription engines |
| [Guitar Pro export](docs/user-guide.md#guitar-tablature-and-guitar-pro) | Combining parts, choosing tunings, and checking timing |

## Contributing

Found a bug or want to improve something? [Open an issue](https://github.com/zcagdasgurbuz/StemLab/issues) or send a pull request. Small fixes, documentation improvements, and reports from different audio devices are especially welcome.

Fork the repository, create a branch, and open a pull request against `main`. Include what changed and how you tested it. A screenshot helps for UI changes. For audio problems, include your output device, buffer size, and steps to reproduce the issue.

Run both test suites from the repository root.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests
node --test frontend/tests/*.test.mjs
```

Please keep personal projects, recordings, model weights, and generated exports out of pull requests.

## Acknowledgments

Special thanks to [Ultimate Vocal Remover](https://github.com/Anjok07/ultimatevocalremovergui), Anjok07 and the UVR developers, [python-audio-separator](https://github.com/nomadkaraoke/python-audio-separator), and the researchers and maintainers behind the separation and transcription models. See [project credits and third-party notices](ACKNOWLEDGMENTS.md).

## License

StemLab's original code and documentation are available under the [MIT License](LICENSE). Third-party libraries and models retain their own licenses. Some optional model weights are restricted to noncommercial use. Check the [model terms](ACKNOWLEDGMENTS.md#analysis-and-transcription) before using them.
