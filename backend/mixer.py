"""One frame cursor for every track. Decode and resample before publication."""
from dataclasses import dataclass
from math import gcd
from pathlib import Path
from threading import Lock

import numpy as np
import soundfile as sf

RATE = 44100


@dataclass(frozen=True)
class Track:
    name: str
    samples: np.ndarray
    peaks: list

    @classmethod
    def read(cls, path, name=None):
        data, rate = sf.read(path, dtype="float32", always_2d=True)
        if not len(data) or data.shape[1] > 2:
            raise ValueError("Choose nonempty mono or stereo audio.")
        if rate != RATE:
            from scipy.signal import resample_poly
            divisor = gcd(rate, RATE)
            data = resample_poly(data, RATE // divisor, rate // divisor, axis=0)
        if data.shape[1] == 1:
            data = data.repeat(2, axis=1)
        data = np.ascontiguousarray(data)
        step = max(1, (len(data) + 1799) // 1800)
        edges = np.arange(0, len(data), step)
        peaks = np.maximum.reduceat(np.abs(data).max(axis=1), edges)
        return cls(name or Path(path).stem, data, peaks.round(4).tolist())


def routing(tracks, settings):
    if len(settings) != len(tracks):
        raise ValueError("Track count changed")
    solo = any(s["solo"] for s in settings)
    result = []
    for track, s in zip(tracks, settings):
        pan, gain = float(s["pan"]), float(s["gain"])
        if not (-1 <= pan <= 1 and -60 <= gain <= 6):
            raise ValueError("Invalid mixer setting")
        if s["mute"] or (solo and not s["solo"]):
            continue
        level = 10 ** (gain / 20) if gain > -60 else 0
        result.append((track.samples, np.array(
            [level * min(1, 1-pan), level * min(1, 1+pan)], dtype="float32")))
    return result


class Mixer:
    def __init__(self, fade_frames=round(RATE * 0.005)):
        self.lock = Lock()
        # Only the output thread updates the previous block's routing and cursor.
        self.previous = None
        self.expected = 0
        self.fade = np.linspace(0, 1, fade_frames, dtype="float32")[:, None]
        self.inverse = 1 - self.fade
        self.tail = np.empty((fade_frames, 2), dtype="float32")
        self.tracks = []
        self.routes = []
        self.settings = []
        self.length = self.frame = self.underruns = 0
        self.playing = False
        self.peak = 0.
        self.scratch = np.empty((4096, 2), dtype="float32")

    def load(self, tracks, settings, preserve=False):
        routes = routing(tracks, settings)
        with self.lock:
            self.tracks, self.routes = tracks, routes
            self.settings = [dict(s) for s in settings]
            self.length = max((len(t.samples) for t in tracks), default=0)
            if preserve:
                self.frame = min(self.frame, self.length)
                self.playing = self.playing and self.frame < self.length
            else:
                self.frame = self.underruns = 0
                self.playing = False
            self.peak = 0.

    def replace_source(self, index, children):
        # Switch all routes together so the render thread crossfades only once.
        tracks = self.tracks.copy()
        tracks[index+1:index+1] = children
        settings = [dict(s) for s in self.settings]
        settings[index+1:index+1] = [dict(settings[index], mute=False) for _ in children]
        settings[index].update(mute=True, solo=False)
        routes = routing(tracks, settings)
        with self.lock:
            self.tracks, self.settings, self.routes = tracks, settings, routes
        return settings

    def reorder(self, indices):
        # Routes hold audio references. A visual move needs no new crossfade.
        with self.lock:
            self.tracks = [self.tracks[i] for i in indices]
            self.settings = [self.settings[i] for i in indices]

    def mix(self, settings):
        if settings == self.settings:
            return
        tracks = self.tracks
        routes = routing(tracks, settings)
        with self.lock:
            if tracks is self.tracks:
                self.routes = routes
                self.settings = [dict(s) for s in settings]

    def transport(self, playing=None, frame=None):
        with self.lock:
            if frame is not None:
                self.frame = min(self.length, max(0, int(frame)))
            if playing is not None:
                if playing and self.frame == self.length:
                    self.frame = 0
                self.playing = bool(playing and self.length)

    def status(self):
        with self.lock:
            peak, self.peak = self.peak, 0.
            return dict(frame=self.frame, playing=self.playing, peak=peak,
                        underruns=self.underruns)

    def _sum(self, out, start, routes):
        out.fill(0)
        frames = len(out)
        for data, gains in routes:
            count = min(frames, len(data)-start)
            for offset in range(0, count, len(self.scratch)):
                size = min(count-offset, len(self.scratch))
                buf = self.scratch[:size]
                np.multiply(data[start+offset:start+offset+size], gains, out=buf)
                out[offset:offset+size] += buf

    def render(self, out, frames, timing=None, status=None):
        if status and status.output_underflow:
            self.underruns += 1
        with self.lock:
            start = self.frame
            routes = self.routes if self.playing else None
            if self.playing:
                self.frame = min(start + frames, self.length)
                self.playing = self.frame < self.length

        old = self.previous
        if routes is None and old is None:
            out.fill(0)
            return
        self._sum(out, start, routes or ())
        # Continue the old audio at its own cursor while the new mix fades in.
        # Complementary weights preserve unchanged signals at unity gain.
        if routes is not old or start != self.expected:
            n = min(frames, len(self.fade))
            if n:
                tail = self.tail[:n]
                self._sum(tail, self.expected, old or ())
                if n < len(self.fade):
                    # Very small callback buffers still finish the ramp in one block.
                    ramp = np.linspace(0, 1, n, dtype="float32")[:, None]
                    np.multiply(tail, 1-ramp, out=tail)
                    out[:n] *= ramp
                else:
                    tail *= self.inverse
                    out[:n] *= self.fade
                out[:n] += tail
        self.previous = routes
        self.expected = start + frames
        self.peak = max(self.peak, float(out.max()), -float(out.min()))
        np.clip(out, -1, 1, out=out)
