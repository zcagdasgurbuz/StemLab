"""Offline stereo pitch shifting. Run the native processor outside the audio process."""
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mixer import RATE, Track


def validate(semitones):
    if type(semitones) is not int or not 1 <= abs(semitones) <= 12:
        raise ValueError("Choose a nonzero whole number from -12 to +12 semitones.")


def transpose(samples, semitones, bass=False):
    validate(semitones)
    try:
        from python_stretch import Signalsmith
    except ImportError:
        # Portable installations can keep the wheel local to this checkout.
        sys.path.append(str(Path(__file__).resolve().parents[1] / "Cache" / "pitch-shift"))
        from python_stretch import Signalsmith
    if not len(samples) or not np.isfinite(samples).all():
        raise ValueError("Pitch shift needs nonempty, finite audio.")
    engine = Signalsmith.Stretch()
    engine.preset(2, RATE)
    # More overlap than the realtime preset for pitch accuracy on sustained notes.
    block = 16384 if bass else 8192
    engine.configure(2, block, block // 16)
    engine.setTransposeSemitones(semitones)
    # The offline wrapper handles latency. Pad both boundaries to include short clips.
    padded = np.zeros((2, len(samples) + 2*block), dtype="float32")
    padded[:, block:-block] = samples.T
    shifted = engine.process(padded)[:, block:-block].T
    if shifted.shape != samples.shape or not np.isfinite(shifted).all():
        raise ValueError("Pitch shifter returned invalid or misaligned audio.")
    return shifted


class PitchJob:
    def __init__(self):
        self.cancel = Event()
        self.status = "Preparing audio…"

    def render(self, source, path, semitones, bass):
        args = [sys.executable, "-X", "utf8", str(Path(__file__).resolve()),
                str(source), str(path), str(semitones), str(int(bass))]
        with subprocess.Popen(args, stderr=subprocess.PIPE, stdout=subprocess.DEVNULL,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as worker:
            while True:
                if self.cancel.is_set():
                    worker.kill()
                try:
                    _, error = worker.communicate(timeout=.15)
                    break
                except subprocess.TimeoutExpired:
                    continue
            if self.cancel.is_set():
                return
            if worker.returncode:
                msg = error.decode("utf8", errors="replace").strip().splitlines()
                if "python_stretch" in str(msg):
                    raise RuntimeError("Install python-stretch from requirements.txt and restart StemLab.")
                raise RuntimeError(msg[-1] if msg else "The pitch processor stopped unexpectedly.")

    def run(self, lib, key, ids, lengths, semitones, in_place=False):
        validate(semitones)
        if type(in_place) is not bool:
            raise ValueError("Invalid pitch shift output mode.")
        rows = {r["id"]: r for r in lib.tracks(key)}
        if not ids or len(set(ids)) != len(ids) or not set(ids) <= rows.keys() or not all(lengths):
            raise ValueError("Select online tracks in the current project.")
        with tempfile.TemporaryDirectory(dir=lib.staging) as folder:
            files = {}
            for i, (tid, frames) in enumerate(zip(ids, lengths, strict=True)):
                if self.cancel.is_set():
                    return None
                row = rows[tid]
                self.status = f"Shifting {i+1} of {len(ids)} · {row['name']}"
                path = Path(folder) / f"{i}.wav"
                bass = row["instrument"] == "bass" or (not row["instrument"] and
                        "bass" in row["name"].casefold().split())
                self.render(lib.path(row["digest"]), path, semitones, bass)
                if self.cancel.is_set():
                    return None
                info = sf.info(path)
                if (info.frames, info.channels, info.samplerate) != (frames, 2, RATE):
                    raise ValueError("Pitch-shifted audio is out of sync.")
                files[tid] = path
            if in_place:
                self.status = "Saving changes."
                assets = {tid: lib._publish(path, key) for tid, path in files.items()}
                settings = dict(mode="in_place", semitones=semitones, engine="Signalsmith Stretch")
                replacements = lib.replace_audio(key, assets, ids, "pitch_shift", settings, None, None)
                return [replacements[tid] for tid in ids]
            self.status = "Saving child tracks…"
            return lib.save_pitch(key, files, semitones)


if __name__ == "__main__":
    src, dest, shift, low = sys.argv[1:]
    audio = Track.read(src).samples
    sf.write(dest, transpose(audio, int(shift), bool(int(low))), RATE, subtype="FLOAT")
