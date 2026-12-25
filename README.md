# StemLab

A personal Windows workstation for AI stem separation and multitrack listening. The first desktop milestone covers playback and mix comparison. See the [architecture decision](docs/decisions/001-architecture.md).

## Run on Windows

Use Python 3.12, Node 24, and WebView2. In PowerShell from the repository root run

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\StemLab.cmd
```

The launcher prefers the virtual environment, then tries the existing ComfyUI Easy Install interpreter under Documents, then Python on PATH. It installs nothing. The current TypeScript view uses Node to strip types at launch. React and Vite are deferred until packages are available.

## Listen

Open stems replaces the current session. Select several files together. Each starts at frame zero. A previous prototype session in Projects loads at launch if its WAVs are present. Changes are in memory only. Opening another session or closing the window discards both mixes.

- Space toggles playback. Home rewinds. Click the ruler or a waveform to seek.
- M mutes a track. S solos it. Double-click a slider to reset it.
- A and B begin identical. Solo a track in A and press B to compare with the full mix. Copy A to B before editing B if you need a shared starting point.
- Gain uses a nonlinear fader. The bottom is silent, 10% is -30 dB, 30% is -15 dB, 75% is unity and the top is +6 dB.
- Pause playback to change the output buffer. Try 1024 frames first, 2048 for more scheduling headroom or 512 for lower latency. The footer shows the device latency and any driver-reported underruns. Changing buffer size resets the counter. The selection lasts until the app closes.
- The meter turns red above full scale. Reduce gain on overlapping tracks. Waveforms are individually scaled.

## Verify

Run these commands with the project Python environment active.

```powershell
python backend/tests/test_mixer.py
python backend/benchmark.py path\to\audio.wav
```

The benchmark mixes independent six-second copies of a local recording for four seconds per configuration. It zeroes output before the device receives it. On the development Focusrite via WASAPI at 44.1 kHz and 512 frames, 6 / 20 / 53 tracks took 0.106 / 0.190 / 0.268 ms at the 99th percentile. No underruns were reported. The driver reported 23.22 ms output latency. This excludes concurrent GPU inference and long-session memory pressure.

## Scope

Python owns the frame clock, audio device and in-memory stereo buffers. Only controls, status and waveform previews cross the desktop bridge. Full audio is decoded into RAM. The app does not yet save mixes, merge, export or run separation. The experimental ONNX engine and API in App are separate from the desktop process.

Keep recordings, models, exported audio, local projects and caches outside version control.
