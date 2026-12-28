<p align="center"><img src="frontend/StemLab.svg" width="80" alt=""></p>

# StemLab

A local audio separation and editing app for Windows.

[Download for Windows](https://github.com/zcagdasgurbuz/StemLab/releases) · [User guide](docs/user-guide.md) · [Model setup](docs/models.md) · [Issues](https://github.com/zcagdasgurbuz/StemLab/issues)

![StemLab mixer with a muted full mix, four stems and a chord timeline](docs/images/mixer.png)

*The mixer with simulated demo data.*

## Why did I build this?

I play guitar and spend quite a bit of time trying to figure out what other people are playing.

I used to pay for an online service to separate instruments so I could listen to individual parts and make backing tracks. At some point I started wondering why I was paying for something I could probably run on my own computer.

Turns out there are quite a few excellent open-source models out there.

I tried a couple of apps and eventually decided to build something that fit the way I learn songs. I wanted to solo the guitar, hear what the bass was doing underneath it, then mute the guitar and play along. Sometimes I wanted to split a track a second time or fix a few seconds that ended up in the wrong place.

Then I started adding features as I needed them.

I built most of this over a few days with considerable help from ChatGPT and Codex. I'm a software engineer, but audio processing and machine learning aren't exactly my areas of expertise. This is still an alpha. Expect bugs, unfinished features and probably a few questionable design decisions. Keep backups of recordings you care about.

## What does it do?

- Separate vocals and instruments, then run another model on any of the resulting tracks.
- Listen to tracks together, adjust levels and pan, or mute everything except the parts you're working on.
- Move or combine sections of audio without changing their timing.
- Reduce reverb and background noise.
- Shift the pitch of a backing track to match your tuning and start playback with a count-in.
- Estimate tempo, key, chords and notes, follow along during playback and export an editable multitrack Guitar Pro 5 score.
- Export individual stems, selected tracks or the whole mix.

Audio processing runs on your computer. You don't need a StemLab account or a subscription. You'll need an internet connection to download models and optional dependencies. Your recordings stay on your machine.

## Working with separated tracks

On one recording, the beginning of the *Other* track had a few percussion hits. At the end, there was a guitar part missing from the *Guitar* track.

I wanted to put the first bit back with the drums and the last bit back with the guitar without opening another app. That's why StemLab lets you [move just the sections you select](docs/user-guide.md#edit-merge-and-export).

You can also take a stem and split it further. For example, isolate the drums, then run DrumSep on that track to hear the kick and snare separately.

## Which model should I try?

I've had particularly good results with **BS RoFormer SW** for a full band. That's usually where I start. If you want a six-part split with a model you can download inside StemLab, try **HTDemucs 6s**.

| Model | What I use it for |
| --- | --- |
| BS RoFormer SW | Splitting a band into vocals, guitar, piano, bass, drums and everything else |
| HTDemucs 6s | A second take on the same six parts |
| HTDemucs / HTDemucs FT | Vocals, drums, bass and other |
| UVR Instrumental HQ 3 | Making a backing track without vocals |
| MVSep Mega 53 | Looking for a particular instrument, like harmonica |
| DrumSep | Separating the pieces of a drum kit |
| De-Reverb / DeNoise | Cleaning up an isolated track |
| MuScriptor | Transcribing notes from an isolated part |

Some models are available under **Models → Browse**. Others, including BS RoFormer SW, need a compatible local file. The [model guide](docs/models.md) covers filenames, device settings and which outputs to keep.

## Music analysis and transcription

I wanted to see what I was hearing, too. You can follow a song on a beat-by-beat chord sheet, inspect the notes in a particular part and combine several parts in one Guitar Pro file.

I've had some surprisingly good results with isolated guitar and vocal tracks. I've also had results that made absolutely no musical sense. Listen back and check the notes, rhythm and fingerings before you spend an afternoon learning them.

[How to analyze a track](docs/user-guide.md#analyze-in-the-mixer) · [Exporting to Guitar Pro](docs/user-guide.md#guitar-tablature-and-guitar-pro)

## Getting started

Download the **Windows x64 ZIP** from [Releases](https://github.com/zcagdasgurbuz/StemLab/releases), extract the entire archive somewhere writable and run **StemLab.exe**. Choose the file ending in `windows-x64.zip`. GitHub's source archives are for building the app yourself.

If you already have stems, choose **Open folder** and select the folder containing them. You can start mixing without installing any models.

To separate a recording yourself, here's one way to get started.

1. Open **Models → Setup** and install the separator for your hardware. Choose NVIDIA GPU if you have a compatible card, otherwise choose CPU.
2. In **Browse**, download **HTDemucs 6s**.
3. Create a project and choose **Add track** to import a recording.
4. Select the recording, click **Process** and choose the model under **Installed**.
5. Choose a device under **Run on**, click **Load model**, check the parts you want to keep and click **Process**.

StemLab mutes the original so you can hear the new tracks together. You can unmute it at any time.

A dedicated GPU is optional. CUDA and DirectML support depend on the model and installed runtime. The [Windows guide](docs/windows.md) covers WebView2, installation and troubleshooting.

## Files and projects

**Import** WAV, FLAC, MP3, OGG, AIFF, M4A or MP4. For MP4 and M4A, StemLab extracts the first audio stream and saves only the audio.

**Export** WAV, FLAC, MP3 or Guitar Pro 5. You can have StemLab create a folder named after your project for audio exports.

Projects go in `Documents\StemLab` by default. You can change the project and export folders in **Settings → Projects**. Application settings live in `%LOCALAPPDATA%\StemLab`.

Each `.stemlab` folder contains its own audio, mix settings and analysis. Once an import finishes, you can move the original recording without breaking the project. To take your work to another computer, copy the entire project folder.

## Running from source

You'll need Python 3.12 x64, Node.js 24 and the Microsoft Edge WebView2 Runtime.

```powershell
git clone https://github.com/zcagdasgurbuz/StemLab.git
cd StemLab
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\StemLab.cmd
```

If you'd prefer to launch the app without a terminal window, run `.\Build-Launcher.ps1` once, then open `StemLab.exe`.

## Contributing

This is a personal project that I decided to share in case someone else finds it useful. If you have an idea, find a bug or know a better way to implement something, feel free to [open an issue](https://github.com/zcagdasgurbuz/StemLab/issues) or send a pull request against `main`.

I'd particularly appreciate contributions from people who know more about audio processing and music transcription than I do.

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
