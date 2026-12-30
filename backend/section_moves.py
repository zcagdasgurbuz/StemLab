"""Move audio between synchronized tracks without changing the original assets."""
from tempfile import TemporaryDirectory
from pathlib import Path

import numpy as np
import soundfile as sf

from mixer import RATE


def plan_moves(source, sections, tracks):
    if source not in tracks or not isinstance(sections, list) or not sections:
        raise ValueError("Select a track and at least one section.")
    moves = []
    for part in sections:
        if not isinstance(part, dict):
            raise ValueError("Invalid section.")
        start, end, target = (part.get(k) for k in ("start", "end", "target"))
        if (not isinstance(target, str) or target == source or target not in tracks
                or not len(tracks[target].samples)):
            raise ValueError("Choose another online track for each section.")
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(tracks[source].samples):
            raise ValueError("Check the section start and end times.")
        moves.append((start, end, target))
    moves.sort()
    if any(a[1] > b[0] for a, b in zip(moves, moves[1:])):
        raise ValueError("Sections cannot overlap.")
    return moves


def section_input(folder, samples, section):
    if not (isinstance(section, list) and len(section) == 2
            and all(type(n) is int for n in section)
            and 0 <= section[0] < section[1] <= len(samples)):
        raise ValueError("Choose a section within the source track.")
    start, end = section
    path = folder / "selection.wav"
    sf.write(path, samples[start:end], RATE, subtype="FLOAT")
    return path


def align_section_outputs(folder, samples, metadata):
    """Place processed clips and the complementary source on the original timeline."""
    start, end = metadata["section"]
    stems = metadata["stems"]
    for i in range(len(stems)):
        path = folder / f"{i}.wav"
        clip, rate = sf.read(path, dtype="float32", always_2d=True)
        if rate != RATE or clip.shape != (end-start, 2):
            raise ValueError("Processed section is out of sync.")
        render_sections(path, samples[:0], [(start, end, clip)], length=len(samples), clip_start=start)
    render_sections(folder / f"{len(stems)}.wav", samples, [(start, end, samples)], subtract=True)
    metadata["stems"] = [*stems, "Untouched"]


def render_sections(path, samples, regions, subtract=False, length=0, *, clip_start=None):
    # Complementary ramps keep the sum unchanged at unity, even at block boundaries.
    length = max(length, len(samples), max(end for _, end, _ in regions))
    with sf.SoundFile(path, "w", RATE, 2, format="WAV", subtype="FLOAT") as out:
        for base in range(0, length, 65536):
            stop = min(length, base + 65536)
            block = np.zeros((stop-base, 2), dtype="float32")
            original = samples[base:stop]
            block[:len(original)] = original
            for start, end, source in regions:
                lo, hi = max(base, start), min(stop, end)
                if lo >= hi:
                    continue
                offset = clip_start or 0
                audio = source[lo-offset:hi-offset].copy()
                fade = min(round(.005 * RATE), (end-start)//2)
                if fade:
                    if start and lo < start + fade:
                        edge = min(hi, start + fade)
                        audio[:edge-lo] *= (np.arange(lo-start, edge-start) / fade)[:, None]
                    if end < (length if clip_start is not None else len(source)) and hi > end - fade:
                        edge = max(lo, end-fade)
                        audio[edge-lo:] *= (np.arange(end-edge-1, end-hi-1, -1) / fade)[:, None]
                if subtract:
                    block[lo-base:hi-base] -= audio
                else:
                    block[lo-base:hi-base] += audio
            if not np.isfinite(block).all():
                raise ValueError("Invalid audio in section.")
            out.write(block)


def move_sections(lib, key, tracks, source, sections):
    rows = {r["id"]: r for r in lib.tracks(key)}
    if list(rows) != list(tracks):
        raise ValueError("Track list changed. Reopen the project.")
    moves = plan_moves(source, sections, tracks)
    groups = {source: moves}
    for move in moves:
        groups.setdefault(move[2], []).append(move)
    assets = {}
    with TemporaryDirectory(dir=lib.staging) as folder:
        path = Path(folder) / "sections.wav"
        for tid, parts in groups.items():
            regions = [(start, end, tracks[source].samples) for start, end, _ in parts]
            render_sections(path, tracks[tid].samples, regions, tid == source)
            assets[tid] = lib._publish(path, key)

    return commit_sections(lib, key, rows, assets, list(groups), moves)[source]


def merge_sections(lib, key, tracks, sections, name, mode):
    rows = {r["id"]: r for r in lib.tracks(key)}
    if list(rows) != list(tracks):
        raise ValueError("Track list changed. Reopen the project.")
    if mode not in ("copy", "move") or not isinstance(name, str) or not 1 <= len(name.strip()) <= 100:
        raise ValueError("Choose Copy or Move and enter a track name.")
    if not isinstance(sections, list) or not sections:
        raise ValueError("Select sections on at least two tracks.")
    groups = {}
    for part in sections:
        if not isinstance(part, dict) or not isinstance(part.get("source"), str):
            raise ValueError("Invalid section.")
        source = part["source"]
        if source not in tracks:
            raise ValueError("Unknown source track.")
        start, end = part.get("start"), part.get("end")
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(tracks[source].samples):
            raise ValueError("Check the section start and end times.")
        groups.setdefault(source, []).append((start, end))
    if len(groups) < 2:
        raise ValueError("Select sections on at least two tracks.")

    # Join touching intervals so an internal boundary does not introduce a dip.
    regions, assets = [], {}
    for tid, spans in groups.items():
        joined = []
        for start, end in sorted(spans):
            if joined and start < joined[-1][1]:
                raise ValueError("Sections on the same track cannot overlap.")
            if joined and start == joined[-1][1]:
                start = joined.pop()[0]
            joined.append((start, end))
        groups[tid] = [(a, b, tracks[tid].samples) for a, b in joined]
        regions.extend(groups[tid])
    with TemporaryDirectory(dir=lib.staging) as folder:
        path = Path(folder) / "sections.wav"
        # A zero-length base avoids allocating a full song of silence.
        render_sections(path, np.empty((0, 2), dtype="float32"), regions,
                        length=max(len(tracks[t].samples) for t in groups))
        merged = lib._publish(path, key)
        if mode == "move":
            for tid, parts in groups.items():
                render_sections(path, tracks[tid].samples, parts, subtract=True)
                assets[tid] = lib._publish(path, key)
    return commit_sections(lib, key, rows, assets, list(groups), sections, merged, name.strip(), mode)


def commit_sections(lib, key, rows, assets, inputs, moves, merged=None, name=None, mode=None):
    kind = "merge_sections" if merged else "move_sections"
    settings = dict(rate=RATE, moves=moves)
    if merged:
        settings["mode"] = mode
    return lib.replace_audio(key, assets, inputs, kind, settings, merged, name)
