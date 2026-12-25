"""Exercise the actual output stream silently with independent copies of a clip."""
import argparse
import sys
import time
from pathlib import Path

import numpy as np
import sounddevice as sd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mixer import Mixer, RATE, Track
from output import start_output


def measure(clip, count):
    mixer = Mixer()
    tracks = [Track(str(i), clip.copy(), []) for i in range(count)]
    mixer.load(tracks, [dict(gain=-40, pan=0, mute=False, solo=False)] * count)
    times = []

    def callback(out, frames, timing, status):
        begin = time.perf_counter()
        try:
            mixer.render(out, frames, timing, status)
        finally:
            out.fill(0)
        times.append((time.perf_counter()-begin)*1000)

    mixer.transport(True)
    stream = start_output(callback)
    try:
        time.sleep(4)
        if not stream.active or not times or not mixer.frame:
            raise RuntimeError("No active audio callback")
        device = sd.query_devices(stream.device)
        print(count, "tracks", sd.query_hostapis(device["hostapi"])["name"],
              stream.blocksize, "frames", round(stream.latency*1000, 2), "ms latency",
              "p99 ms", round(float(np.percentile(times, 99)), 3),
              "underruns", mixer.underruns, flush=True)
    finally:
        stream.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("audio")
    args = parser.parse_args()
    samples = Track.read(args.audio).samples
    if len(samples) < 6*RATE:
        parser.error("Choose at least six seconds of audio.")
    start = (len(samples) - 6*RATE)//2
    for n in (6, 20, 53):
        measure(samples[start:start+6*RATE], n)
