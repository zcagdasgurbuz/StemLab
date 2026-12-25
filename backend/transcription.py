"""MuScriptor inference stays in the cancellable analysis worker."""
import os
from pathlib import Path
import sys

import analysis_models as models

PACKAGES = models.CACHE / "muscriptor-packages"
FOLDER = "muscriptor-medium"
SHA = "ac80adbdf85d87231735fd948af7013441c0afced316c4e9067fd5d8a7fb97ec"
ENGINE = "muscriptor-0.4.0-medium-" + SHA[:12] + "-v1"
INSTRUMENTS = (
    "auto", "acoustic_guitar", "clean_electric_guitar", "distorted_electric_guitar",
    "electric_bass", "acoustic_bass", "voice", "drums", "acoustic_piano", "electric_piano",
    "violin", "viola", "cello", "contrabass", "string_ensemble", "synth_strings",
    "orchestral_harp", "chromatic_percussion", "organ", "timpani", "orchestra_hit",
    "trumpet", "trombone", "tuba", "french_horn", "brass_section", "soprano_and_alto_sax",
    "tenor_sax", "baritone_sax", "oboe", "english_horn", "bassoon", "clarinet",
    "flutes", "synth_lead", "synth_pad",
)


def folder():
    custom = os.environ.get("STEMLAB_MUSCRIPTOR_DIR")
    if custom:
        return Path(custom)
    local = models.MODELS / FOLDER
    return local if (local / "model.safetensors").exists() else Path.home() / "Downloads" / FOLDER


def status():
    path = folder()
    problem = ""
    if not models.PYTHON.is_file() or not (PACKAGES / ".ready").is_file():
        problem = "Run Setup-MuScriptor.ps1 in the StemLab folder."
    elif not all((path / f).is_file() for f in ("model.safetensors", "config.json")):
        problem = f"Place model.safetensors and config.json in {path}."
    return dict(problem=problem, instruments=INSTRUMENTS)


def collect(events, duration):
    from music_features import NAMES
    notes = []
    for event in events:
        start = getattr(event, "start_event", None)
        if start is None:
            continue
        a, b = max(0., float(start.start_time)), min(duration, float(event.end_time))
        if not 0 <= a < b <= duration:
            continue
        midi = int(start.pitch)
        name = NAMES[midi % 12] + str(midi // 12 - 1)
        notes.append([a, b, name, start.instrument, midi])
    # End events can arrive in a different order from the original attacks.
    return sorted(notes, key=lambda n: (n[0], n[4]))


def run(samples, rate, instrument):
    problem = status()["problem"]
    if problem:
        raise ValueError(problem)
    weights = folder() / "model.safetensors"
    try:
        models.verify(weights, SHA)
    except ValueError:
        raise ValueError("MuScriptor Medium checksum mismatch. Check the model download.") from None
    os.environ["HF_HUB_OFFLINE"] = "1"
    sys.path.insert(0, str(PACKAGES))
    import torch
    from muscriptor import TranscriptionModel

    device = "cuda" if torch.cuda.is_available() else "cpu"
    with torch.inference_mode():
        model = TranscriptionModel.load_model(weights_path=weights, device=device)
        audio = torch.from_numpy(samples.T.copy())
        events = model.transcribe((audio, rate), instruments=None if instrument == "auto" else [instrument],
                                  batch_size=1)
        return dict(notes=collect(events, len(samples) / rate), noteDevice=device)
