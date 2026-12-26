"""Offline audio rendering from immutable mixer buffers."""
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf

from mixer import RATE, routing, master_level


# libsndfile CBR compression values for 44.1 kHz stereo. Tests check MPEG headers.
CBR = {"128": .65, "192": .42, "256": .20, "320": .05}


def render(path, tracks, settings, subtype="FLOAT", audible=False, levels=True, fmt="WAV", peak_mode=None, target_db=-1, master_db=0.):
    options = {}
    if fmt == "MP3" and subtype in CBR:
        options = dict(bitrate_mode="CONSTANT", compression_level=CBR[subtype])
        subtype = "MPEG_LAYER_III"
    elif fmt not in ("WAV", "FLAC") or subtype not in ("PCM_16", "PCM_24", "FLOAT") or (
            fmt == "FLAC" and subtype == "FLOAT"):
        raise ValueError("Unsupported export format.")
    if not audible:
        settings = [dict(mute=False, solo=False, gain=s["gain"] if levels else 0,
                         pan=s["pan"] if levels else 0) for s in settings]
    level = master_level(master_db) if audible else 1.
    routes = routing(tracks, settings)
    if audible:
        routes = [(data, gains) for data, gains in routes if gains.any()]
        missing = {id(data) for data, _ in routes if not len(data)}
        offline = [t.name for t in tracks if id(t.samples) in missing]
        if offline:
            raise ValueError("Mute or restore offline tracks before exporting: " + ", ".join(offline))
    if not routes or any(not len(data) for data, _ in routes):
        raise ValueError("Check for offline tracks or an empty mix.")
    frames = max(len(t.samples) for t in tracks)

    def blocks():
        for start in range(0, frames, 65536):
            block = np.zeros((min(65536, frames-start), 2), dtype="float32")
            for data, gains in routes:
                chunk = data[start:start+len(block)]
                block[:len(chunk)] += chunk * gains
            if level != 1.:
                block *= level
            if not np.isfinite(block).all():
                raise ValueError("Invalid audio in render.")
            yield block

    if peak_mode is None:
        peak_mode = "preserve" if subtype == "FLOAT" else "prevent"
    if peak_mode not in ("preserve", "prevent", "normalize"):
        raise ValueError("Unknown peak handling mode.")
    if peak_mode == "preserve" and subtype != "FLOAT":
        raise ValueError("Preserving peaks requires 32-bit float WAV.")

    # One constant gain per output file, measured after routing and summing.
    # Scan in blocks so even a long mix needs no second full-length buffer.
    gain = 1.0
    if peak_mode != "preserve":
        if peak_mode == "normalize" and (type(target_db) not in (int, float) or not -60 <= target_db <= 0):
            raise ValueError("Choose a normalization target from -60 to 0 dBFS.")
        peak = max(float(np.max(np.abs(block))) for block in blocks())
        ceiling = {"PCM_16": 1 - 2**-15, "PCM_24": 1 - 2**-23}.get(subtype, 1.0)
        if peak_mode == "normalize" and peak:
            gain = min(ceiling, 10 ** (target_db / 20)) / peak
        elif peak > ceiling:
            gain = 10 ** ((-1 if fmt == "MP3" else -0.1) / 20) / peak
    with sf.SoundFile(path, "w", RATE, 2, subtype=subtype, format=fmt, **options) as dest:
        for block in blocks():
            if gain != 1.0:
                np.multiply(block, gain, out=block, dtype=np.float64)
            dest.write(block)


def filename(name):
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)[:100].strip(" .") or "Track"
    if re.match(r"^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", title, re.I):
        title = "_" + title
    return title


def export(folder, tracks, settings, mode, subtype, levels, name, fmt="WAV", peak_mode=None, target_db=-1, master_db=0.):
    if mode not in ("individual", "combined", "mix") or not tracks:
        raise ValueError("Choose tracks and an export mode.")
    batch = [(t.name, [t], [s]) for t, s in zip(tracks, settings, strict=True)] if mode == "individual" else [
        (name, tracks, settings)]
    paths = []
    with TemporaryDirectory(dir=folder) as staging:
        for i, (label, group, controls) in enumerate(batch):
            temp = Path(staging) / f"{i}.part"
            render(temp, group, controls, subtype, mode == "mix", levels, fmt, peak_mode, target_db, master_db)
        for i, (label, _, _) in enumerate(batch):
            base = filename(label)
            temp = Path(staging) / f"{i}.part"
            index = 1
            while True:
                suffix = "" if index == 1 else f" ({index})"
                out = folder / f"{base}{suffix}.{fmt.lower()}"
                try:
                    if os.name == "nt":
                        temp.rename(out)  # Windows refuses to replace an existing file.
                    else:
                        os.link(temp, out)
                    paths.append(str(out))
                    break
                except FileExistsError:
                    index += 1
    return paths
