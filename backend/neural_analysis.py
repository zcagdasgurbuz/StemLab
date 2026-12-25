"""Local, optional model inference. Imported only in the analysis subprocess."""
import os
import sys

import numpy as np
from scipy.ndimage import uniform_filter1d

import analysis_models as models
from mixer import RATE
from music_features import analyze, NAMES


def beat_map(beats, downbeats, duration):
    def clean(values):
        return sorted(set(round(float(t), 4) for t in values if 0 <= t < duration))
    beats, bars = clean(beats), clean(downbeats)
    result = dict(beats=beats, downbeats=bars)
    if len(beats) >= 4:
        result.update(bpm=round(60 / float(np.median(np.diff(beats))), 1),
                      offset=(bars or beats)[0])
    return result


def segments(labels, vocabulary, duration):
    hop = 2048 / 22050
    changes = np.r_[0, np.flatnonzero(np.diff(labels))+1, len(labels)]
    events = []
    for i, j in zip(changes, changes[1:]):
        name = vocabulary[int(labels[i])]
        if name in ("X", "N"):
            continue
        start, end = round(float(i*hop), 4), round(min(duration, float(j*hop)), 4)
        if end > start:
            events.append([start, end, name.replace(":min", "m").replace(":", "")])
    return events


def chordnet(mono, device):
    import torch
    import soxr
    import librosa
    from src.models.chord_net import ChordNet
    from src.utils import idx2voca_chord, extract_normalization_stats

    models.verify(models.WEIGHTS, models.CHORD_SHA)
    state = torch.load(models.WEIGHTS, map_location="cpu", weights_only=True)
    model = ChordNet(n_group=2, f_layer=3, f_head=8, t_layer=4, t_head=8,
                     d_layer=3, d_head=4, dropout=.3)
    model.load_state_dict(state["model_state_dict"])
    model.to(device).eval()
    mean, std = extract_normalization_stats(state)
    cqt = librosa.cqt(soxr.resample(mono, RATE, 22050), sr=22050, n_bins=144,
                      bins_per_octave=24, hop_length=2048)
    features = np.log(abs(cqt)+1e-6).T.astype("float32")
    count = len(features)
    # Average predictions from overlapping 108-frame contexts. Trim padding
    # before smoothing so the last window cannot extend the song.
    x = torch.as_tensor(np.pad(features, ((0, (-count)%108), (0, 0))), device=device)
    windows = x.unfold(0, 108, 54).transpose(1, 2)
    logits = torch.zeros((len(x), 170), device=device)
    votes = torch.zeros((len(x), 1), device=device)
    with torch.inference_mode():
        for i, batch in enumerate(windows.split(12)):
            out, _ = model((batch-mean)/std)
            for j, scores in enumerate(out):
                start = (12*i+j)*54
                logits[start:start+108] += scores
                votes[start:start+108] += 1
        scores = (logits[:count]/votes[:count]).cpu().numpy()
    labels = uniform_filter1d(scores, 7, axis=0).argmax(1)
    return segments(labels, idx2voca_chord(), len(mono)/RATE)


def chord_key(chords):
    """Score major and minor keys by duration of compatible chord functions."""
    roots = {**dict(zip(NAMES, range(12))), "Db":1, "Eb":3, "Gb":6, "Ab":8, "Bb":10}
    evidence = []
    for start, end, name in chords:
        root = name[:2] if name[1:2] in ("#", "b") else name[:1]
        quality = name[len(root):]
        if root not in roots or quality.startswith(("dim", "aug", "sus", "hdim")):
            continue
        minor = quality.startswith("m") and not quality.startswith("maj")
        evidence.append((roots[root], minor, end-start))
    if len({r for r, _, _ in evidence}) < 3:
        return None
    scores = []
    for mode, functions in [
        ("major", {(0,False):3, (2,True):1, (4,True):1, (5,False):2, (7,False):2, (9,True):1}),
        ("minor", {(0,True):3, (3,False):1, (5,True):2, (7,True):1, (7,False):2, (8,False):2, (10,False):2})]:
        for tonic in range(12):
            score = sum(seconds*functions.get(((root-tonic)%12, minor), 0)
                        for root, minor, seconds in evidence)
            scores.append((score, NAMES[tonic]+" "+mode))
    scores.sort(reverse=True)
    return scores[0][1] if scores[0][0] > scores[1][0]*1.08 else None


def run(samples, settings):
    import torch
    sys.path[:0] = [str(models.PACKAGES), str(models.CHORD)]
    os.environ["NUMBA_CACHE_DIR"] = str(models.CACHE / "numba")
    tasks = settings["tasks"]
    mono = samples.mean(axis=1)
    if np.std(mono) < .1*np.std(samples):
        mono = samples[:, 0]
    duration = len(mono)/RATE
    if duration < 1 or np.max(np.abs(mono)) < 1e-6:
        return {}
    device = "cuda" if torch.cuda.is_available() else "cpu"
    # Keep the local tuning, key and melody estimators. Replace just the chord labels.
    result = analyze(samples, set(tasks)-{"tempo"}, settings["tuning"])
    result["device"] = device
    if "tempo" in tasks:
        from beat_this.inference import Audio2Beats
        models.verify(models.BEAT, models.BEAT_SHA)
        tracker = Audio2Beats(str(models.BEAT), device=device)
        beats, bars = tracker(mono, RATE)
        result.update(beat_map(beats, bars, duration))
        del tracker
    if "harmony" in tasks:
        result["chords"] = chordnet(mono, device)
        result["spectralKey"] = result.get("key")
        result["key"] = chord_key(result["chords"]) or result["spectralKey"]
    return result
