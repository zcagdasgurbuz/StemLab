"""Stereo waveform inference with half-window overlap and sample-aligned outputs."""
from contextlib import ExitStack
from pathlib import Path
import numpy as np
import soundfile as sf

from mixer import RATE, Track


def separate(infer, model, source, destination, names, progress, strength=100):
    names = list(names)
    if not names or len(names) != len(set(names)):
        raise ValueError("Select at least one distinct stem.")
    indices = [model["stems"].index(s) for s in names]
    n = model["record"]["runtime"]["chunk_size_samples"]
    hop = n // 2
    audio = Track.read(source).samples
    length = len(audio)
    total = (length + hop - 1) // hop + 1
    padded = np.pad(audio, ((hop, 2*hop), (0,0)), mode="reflect")
    window = np.hanning(n + 1)[:-1].astype("float32")
    with ExitStack() as stack:
        files = [stack.enter_context(sf.SoundFile(Path(destination)/f"{j}.wav", "w",
                                                  RATE, 2, subtype="FLOAT"))
                 for j in range(len(names))]
        progress(0, total)  # The first inference can take minutes on large models.
        tail = None
        for i in range(total):
            start = i * hop
            chunk = padded[start:start+n]
            output = infer(chunk)
            if output.shape != (len(model["stems"]), 2, n):
                raise ValueError("Unexpected waveform dimensions.")
            if strength != 100:
                output = chunk.T[None] + (output - chunk.T[None]) * (strength / 100)
            current = output[indices] * window
            if not np.isfinite(current).all():
                raise ValueError("Invalid audio returned by model.")
            if tail is not None:
                count = min(hop, length - (i-1)*hop)
                for dest, samples in zip(files, tail + current[:, :, :hop]):
                    dest.write(samples[:, :count].T)
            tail = current[:, :, hop:].copy()
            progress(i+1, total)
    return length
