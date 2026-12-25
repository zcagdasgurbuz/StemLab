"""Offline audio rendering from immutable mixer buffers."""
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

import numpy as np
import soundfile as sf

from mixer import RATE, routing


# libsndfile CBR compression values for 44.1 kHz stereo. Tests check MPEG headers.
CBR = {"128": .65, "192": .42, "256": .20, "320": .05}


def render(path, tracks, settings, subtype="FLOAT", audible=False, levels=True, fmt="WAV"):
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
    routes = routing(tracks, settings)
    if audible:
        routes = [(data, gains) for data, gains in routes if len(data) and gains.any()]
    if not routes or any(not len(data) for data, _ in routes):
        raise ValueError("Check for offline tracks or an empty mix.")
    frames = max(len(t.samples) for t in tracks)
    with sf.SoundFile(path, "w", RATE, 2, subtype=subtype, format=fmt, **options) as dest:
        for start in range(0, frames, 65536):
            block = np.zeros((min(65536, frames-start), 2), dtype="float32")
            for data, gains in routes:
                chunk = data[start:start+len(block)]
                block[:len(chunk)] += chunk * gains
            if not np.isfinite(block).all():
                raise ValueError("Invalid audio in render.")
            if audible:
                np.clip(block, -1, 1, out=block)
            elif subtype != "FLOAT" and np.abs(block).max() > 1:
                raise ValueError("Peak above 0 dBFS. Lower the gain or use 32-bit float.")
            dest.write(block)


def filename(name):
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)[:100].strip(" .") or "Track"
    if re.match(r"^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", title, re.I):
        title = "_" + title
    return title


def export(folder, tracks, settings, mode, subtype, levels, name, fmt="WAV"):
    if mode not in ("individual", "combined", "mix") or not tracks:
        raise ValueError("Choose tracks and an export mode.")
    batch = [(t.name, [t], [s]) for t, s in zip(tracks, settings)] if mode == "individual" else [
        (name, tracks, settings)]
    paths = []
    with TemporaryDirectory(dir=folder) as staging:
        for i, (label, group, controls) in enumerate(batch):
            temp = Path(staging) / f"{i}.part"
            render(temp, group, controls, subtype, mode == "mix", levels, fmt)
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
