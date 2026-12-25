# StemLab

A personal Windows workstation for separating recordings into stems, comparing versions in sync and exporting mixes for transcription.

## Status

Early prototype. The desktop mixer is planned. See the [architecture decision](docs/decisions/001-architecture.md) for the design and playback test plan.

- `App/engine.py` experiments with local ONNX inference using the INTERSECT runtime and model files.
- `App/server.py` is an experimental local API. Its test mode assumes a specific local Downloads layout. The browser frontend is absent.

Keep recordings, models, exported audio, local projects and caches outside version control.