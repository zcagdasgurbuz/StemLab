# 001 · Local Windows workstation

Accepted 2026-12-24

StemLab is a personal Windows desktop app for listening to stems, comparing separations, splitting again, and exporting a mix for transcription. All media and inference stay local.

## Boundaries

- React and TypeScript render the mixer and timeline in a pywebview window. A small typed bridge carries commands, IDs, progress and playback position. Keep PCM off the bridge.
- Python owns the project, SQLite, filesystem, desktop dialogs and job lifecycle. Start with one GPU job at a time in a separate process. The worker writes temporary outputs. Only the parent publishes completed results.
- One playback engine owns the sample clock and all tracks. Seeks apply to every track at the same frame. The UI reads position from the engine. Keep disk access, inference and UI work outside the audio callback.
- Start with a native-backed Python audio library. If measurements justify Rust, replace only the engine behind the Python interface using PyO3 and maturin. Defer the Rust build toolchain until then.

## Data

Use one local object store shared by projects. Hash the exact stored bytes with SHA-256. Stage writes on the same volume, publish immutable files atomically and then commit references in SQLite. A crash may leave unreferenced files. Cleanup is explicit and previewable. Never delete source files.

Mutable tracks reference assets. Record the inputs, model version, settings and outputs of each operation. Keep intermediate results available. A completed separation mutes its input and activates the selected outputs together. Overlapping estimates can still sum, so choose outputs carefully.

## First milestone

Open a local set of stems in a Windows window. Play, seek, mute, solo, and adjust gain and pan without restarting the transport. Check alignment after repeated seeks and compare playback with the source.

Test 6, 20 and 53 tracks, first idle and then during separation. Record device, sample rate, buffer size, underruns, CPU, memory and control latency. Close other GPU workloads for the baseline and record idle VRAM. Investigate repeatable glitches before deciding whether Rust would help.
