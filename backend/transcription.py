"""Note transcription stays in the cancellable analysis worker."""
import json
import os
from pathlib import Path
import sys

import analysis_models as models
import specialists

PACKAGES = models.CACHE / "muscriptor-packages"
VARIANTS = {
    "large": ("ac4eb6ea87dfc26b6ca6b954c6b967ab87ad4c7d08e078b25214f13ed051f397",
              5465642136, (1536, 24, 48, 1395)),
    "medium": ("ac80adbdf85d87231735fd948af7013441c0afced316c4e9067fd5d8a7fb97ec",
               1228144472, (1024, 16, 24, 1395)),
}
ENGINES = {size: f"muscriptor-0.4.0-{size}-{spec[0][:12]}-v1" for size, spec in VARIANTS.items()}
ENGINES.update({key: spec["engine"] for key, spec in specialists.REGISTRY.items()})


def validate_engine(key, instrument):
    if key not in ENGINES:
        raise ValueError("Unknown note transcription model.")
    spec = specialists.REGISTRY.get(key)
    if spec and spec["instrument"] != instrument:
        raise ValueError(f"{spec['label']} requires {spec['instrument']}.")


def variant(engine):
    return next((size for size, name in ENGINES.items() if name == engine), None)


INSTRUMENTS = (
    "auto", "acoustic_guitar", "clean_electric_guitar", "distorted_electric_guitar",
    "electric_bass", "acoustic_bass", "voice", "drums", "acoustic_piano", "electric_piano",
    "violin", "viola", "cello", "contrabass", "string_ensemble", "synth_strings",
    "orchestral_harp", "chromatic_percussion", "organ", "timpani", "orchestra_hit",
    "trumpet", "trombone", "tuba", "french_horn", "brass_section", "soprano_and_alto_sax",
    "tenor_sax", "baritone_sax", "oboe", "english_horn", "bassoon", "clarinet",
    "flutes", "synth_lead", "synth_pad",
)


def folder(size):
    custom = os.environ.get(f"STEMLAB_MUSCRIPTOR_{size.upper()}_DIR")
    if size == "medium" and not custom:
        custom = os.environ.get("STEMLAB_MUSCRIPTOR_DIR")
    if custom:
        return Path(custom)
    name = f"muscriptor-{size}"
    local = models.MODELS / name
    return local if (local / "model.safetensors").exists() else Path.home() / "Downloads" / name


def problem(size):
    if size in specialists.REGISTRY:
        return specialists.problem(size)
    if not models.PYTHON.is_file() or not (PACKAGES / ".ready").is_file():
        return "Run Setup-MuScriptor.ps1 in the StemLab folder."
    path = folder(size)
    _, length, architecture = VARIANTS[size]
    try:
        if (path / "model.safetensors").stat().st_size != length:
            return f"Check the MuScriptor {size.title()} download in {path}. Expected {length:,} bytes."
        config = json.loads((path / "config.json").read_text(encoding="utf-8"))
        fields = ("dim", "num_heads", "num_layers", "card")
        if isinstance(config, dict) and tuple(config.get(k) for k in fields) == architecture:
            return ""
    except OSError:
        return f"Place model.safetensors and config.json in {path}."
    except ValueError:
        pass
    return f"Check config.json in {path}. Expected MuScriptor {size.title()}."


def status():
    return dict(problems={key: problem(key) for key in ENGINES}, instruments=INSTRUMENTS,
                specialists={key: dict(label=spec["label"], instrument=spec["instrument"])
                             for key, spec in specialists.REGISTRY.items()})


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


def run(samples, rate, instrument, size):
    validate_engine(size, instrument)
    if issue := problem(size):
        raise ValueError(issue)
    if size in specialists.REGISTRY:
        return specialists.run(samples, rate, size)
    weights = folder(size) / "model.safetensors"
    try:
        models.verify(weights, VARIANTS[size][0])
    except ValueError:
        raise ValueError(f"MuScriptor {size.title()} checksum mismatch. Check the model download.") from None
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
