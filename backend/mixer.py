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
        return cls(name or Path(path).stem, data, cls.envelope(data))

    @staticmethod
    def envelope(data, limit=24576):
        # Uniform bins keep the envelope aligned with the visible frame range.
        bins = min(len(data), limit)
        edges = np.arange(bins, dtype=np.int64) * len(data) // bins
        peaks = np.maximum.reduceat(np.abs(data).max(axis=1), edges)
        return peaks.astype(float).round(4).tolist()


def master_level(db):
    if type(db) not in (float, int) or not -60 <= db <= 6:
        raise ValueError("Invalid master gain")
    return 10 ** (db / 20) if db > -60 else 0.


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


@dataclass
class CountIn:
    samples: np.ndarray
    beat_frames: float
    beats: int
    cursor: int = 0

    @classmethod
    def prepare(cls, bpm, meter, bars):
        if (type(bpm) not in (int, float) or not 20 <= bpm <= 400
                or type(bars) is not int or bars not in (1, 2)
                or meter not in ("2/4", "3/4", "4/4", "5/4", "6/8", "7/8", "12/8")):
            raise ValueError("Invalid count-in tempo, meter or length.")
        num, den = map(int, meter.split("/"))
        step = RATE * 60 / bpm * 4 / den
        beats = bars * num
        # Render off the audio thread. Round absolute positions to avoid drift.
        samples = np.zeros(round(step * beats), dtype="float32")
        t = np.arange(round(RATE * .04)) / RATE
        envelope = np.sin(np.pi * np.minimum(t / .002, .5)) * np.exp(-145 * t)
        for i in range(beats):
            start = round(step * i)
            freq, level = (1400, .23) if i % num == 0 else (920, .16)
            samples[start:start+len(t)] = level * envelope * np.sin(2*np.pi*freq*t)
        return cls(samples, step, beats)

    def remaining(self):
        return self.beats - int(self.cursor / self.beat_frames)


class Mixer:
    def __init__(self, fade_frames=round(RATE * 0.005)):
        self.lock = Lock()
        # Only the output thread updates the previous block's routing and cursor.
        self.preview = None
        self.count_in = None
        self.master_db = 0.
        self._level = 1.
        self._previous_level = None
        self.previous = None
        self.expected = 0
        self.fade = np.linspace(0, 1, fade_frames, dtype="float32")[:, None]
        self.inverse = 1 - self.fade
        self._ramp = np.empty_like(self.fade)
        self.tail = np.empty((fade_frames, 2), dtype="float32")
        self.tracks = []
        self.routes = []
        self.settings = []
        self.length = self.frame = self.underruns = 0
        self.playing = False
        self.peak = 0.
        self.scratch = np.empty((4096, 2), dtype="float32")

    def load(self, tracks, settings, preserve=False, master_db=0.):
        level = master_level(master_db)
        routes = routing(tracks, settings)
        with self.lock:
            if self.preview is not None:
                self.preview = None
                self.playing = False
            self.master_db, self._level = master_db, level
            self.tracks, self.routes = tracks, routes
            self.settings = [dict(s) for s in settings]
            self.length = max((len(t.samples) for t in tracks), default=0)
            if preserve:
                self.frame = min(self.frame, self.length)
                self.playing = self.playing and self.frame < self.length
            else:
                self.frame = self.underruns = 0
                self.playing = False
            if not self.playing:
                self.count_in = None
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

    def mix(self, settings, master_db=None):
        if master_db is None:
            master_db = self.master_db
        level = master_level(master_db)
        tracks = self.tracks
        routes = routing(tracks, settings) if settings != self.settings else None
        with self.lock:
            if tracks is self.tracks:
                self.master_db, self._level = master_db, level
                if routes is not None:
                    self.routes = routes
                    self.settings = [dict(s) for s in settings]

    def preview_section(self, index, start, end):
        track = self.tracks[index]
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= len(track.samples):
            raise ValueError("Select a section within the track.")
        settings = dict(self.settings[index], mute=False, solo=False)
        # A view limits playback and the pause fade to the selected samples.
        clip = Track(track.name, track.samples[start:end], [])
        routes = routing([clip], [settings])
        with self.lock:
            self.preview = (routes, start, end)
            self.count_in = None
            self.playing = True

    def transport(self, playing=None, frame=None, count_in=None):
        lead = CountIn.prepare(**count_in) if playing and count_in else None
        with self.lock:
            if self.preview is not None:
                self.preview = None
                self.playing = False
            if playing is not None:
                self.count_in = lead if self.length else None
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
                        previewFrame=self.preview[1] if self.preview else None,
                        countIn=self.count_in.remaining() if self.count_in else 0,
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
        level = self._render_mix(out, frames)
        if level is None:
            self._previous_level = None
            return
        # Ramp just the summed output. Changing master gain never re-mixes tracks.
        previous = self._previous_level
        self._previous_level = level
        n = 0
        if previous is not None and previous != level and len(self.fade):
            n = min(frames, len(self.fade))
            ramp = self._ramp[:n]
            np.multiply(self.fade[:n], level - previous, out=ramp)
            if n < len(self.fade):
                ramp *= (len(self.fade)-1) / max(1, n-1)
            ramp += previous
            out[:n] *= ramp
        if level != 1.:
            out[n:] *= level
        self.peak = max(self.peak, float(out.max()), -float(out.min()))
        np.clip(out, -1, 1, out=out)

    def _render_mix(self, out, frames):
        with self.lock:
            level = self._level
            lead = self.count_in
            if lead is not None:
                n = min(frames, len(lead.samples) - lead.cursor)
                out[:n] = lead.samples[lead.cursor:lead.cursor+n, None]
                lead.cursor += n
                if lead.cursor == len(lead.samples):
                    self.count_in = None
                self.previous = None
                if n == frames:
                    return level
                # The first music sample can fall in the middle of a device block.
                out = out[n:]
                frames -= n
            remaining = None
            if self.preview is not None:
                routes, cursor, end = self.preview
                remaining = end - cursor
                start = len(routes[0][0]) - remaining
                self.playing = frames < remaining
                self.preview = (routes, cursor + frames, end) if self.playing else None
            else:
                start = self.frame
                routes = self.routes if self.playing else None
                if self.playing:
                    self.frame = min(start + frames, self.length)
                    self.playing = self.frame < self.length

        old = self.previous
        if routes is None and old is None:
            out.fill(0)
            return level if lead is not None else None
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
        if remaining is not None and len(self.fade):
            lo, hi = max(0, remaining - len(self.fade)), min(frames, remaining)
            if hi > lo:
                out[lo:hi] *= self.inverse[len(self.fade)-remaining+lo:len(self.fade)-remaining+hi]
        self.previous = routes
        self.expected = start + frames
        return level
