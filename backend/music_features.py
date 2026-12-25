"""Local mixer estimates, in seconds from the beginning of the decoded asset."""
import numpy as np
from scipy import signal, fft, ndimage

RATE = 11025
HOP = 220
NAMES = "C C# D D# E F F# G G# A A# B".split()


def frames(audio, length, hop):
    padded = np.pad(audio, length // 2)
    return np.lib.stride_tricks.sliding_window_view(padded, length)[::hop]


def spectrum(audio, length, hop, nfft):
    windows = frames(audio, length, hop)
    window = np.hanning(length).astype("f")
    for i in range(0, len(windows), 256):
        yield np.abs(fft.rfft(windows[i:i+256] * window, nfft))


def rhythm(audio):
    """Fit a fixed beat period and phase to positive spectral flux."""
    hop = 110
    if len(audio) < 3 * RATE:
        return {}
    bands = np.concatenate([np.log1p(x[:, :300]*5) for x in spectrum(audio, 512, hop, 1024)])
    flux = np.maximum(0, np.diff(bands, axis=0, prepend=bands[:1])).mean(axis=1)
    return fit_tempo(flux, hop)


def fit_tempo(flux, hop):
    flux = np.maximum(0, flux - ndimage.median_filter(flux, size=13))
    flux = ndimage.gaussian_filter1d(flux, 1.2)
    if flux.max() < 1e-5:
        return {}
    corr = signal.correlate(flux, flux, method="fft")[len(flux)-1:]
    corr /= corr[0]
    bpm = np.arange(55, 201, .1)
    periods = 60 * RATE / hop / bpm
    grid = np.arange(len(corr))
    score = sum(np.interp(periods * n, grid, corr, right=0) / np.sqrt(n) for n in range(1, 9))
    score *= np.exp(-.28 * np.log2(bpm/115)**2)
    i = int(score.argmax())
    if score[i] < .32:
        return {}
    period = periods[i]
    phases = np.arange(round(period))
    strengths = np.bincount(np.round(np.arange(len(flux)) % period).astype(int) % len(phases),
                            weights=flux, minlength=len(phases))
    phase = ndimage.gaussian_filter1d(strengths, 1, mode="wrap").argmax()
    return dict(bpm=round(float(bpm[i]), 1), offset=round(float(phase)*hop/RATE, 3))


def chroma(audio, tuning):
    """Interpolate spectral peaks before folding pitches into twelve classes."""
    peaks, weights = [], []
    for mag in spectrum(audio, 4096, 1102, 8192):
        mag = mag[:, :1500]
        mag[:, :38] = 0
        bins = np.argpartition(mag * (mag == ndimage.maximum_filter1d(mag, 7, axis=1)), -20)[:, -20:]
        bins = bins.clip(1, mag.shape[1]-2)
        left, mid, right = (np.take_along_axis(mag, bins+d, axis=1) for d in (-1, 0, 1))
        delta = (.5*(left-right) / np.minimum(left+right-2*mid, -1e-7)).clip(-.5, .5)
        peaks.append(69+12*np.log2((bins+delta)*RATE/8192/440))
        weights.append(np.where((mid > mag.max(axis=1, keepdims=True)*.06) & (mid >= left) & (mid >= right), mid, 0))
    pitch, weight = np.vstack(peaks), np.vstack(weights)
    z = (weight*np.exp(2j*np.pi*pitch)).sum()
    estimate = round(float(440*2**(np.angle(z)/(24*np.pi))), 1) if abs(z) > weight.sum()*.15 else None
    pitch -= 12*np.log2((tuning or estimate or 440)/440)
    c = np.zeros((len(pitch), 12))
    np.add.at(c, (np.arange(len(c))[:, None], np.rint(pitch).astype(int)%12), weight**.65)
    return c, estimate


def harmony(audio, tuning):
    c, estimate = chroma(audio, tuning)
    return classify(c, estimate, len(audio)/RATE)


def classify(c, estimate, duration):
    result = dict(tuning=estimate, chords=[])
    if not c.any():
        return result
    profiles = np.array([[6.35,2.23,3.48,2.33,4.38,4.09,2.52,5.19,2.39,3.66,2.29,2.88],
                         [6.33,2.68,3.52,5.38,2.60,3.53,2.54,4.75,3.98,2.69,3.34,3.17]])
    total = c.sum(axis=0)
    scores = [np.corrcoef(total, np.roll(profile, root))[0,1] if total.std() else 0
              for profile in profiles for root in range(12)]
    best = int(np.argmax(scores))
    if scores[best] > .48 and np.count_nonzero(c.sum(0) > c.sum(0).max()*.12) >= 3:
        result["key"] = NAMES[best%12] + (" minor" if best >= 12 else " major")
    # Smooth the pitch classes and penalize very short chord changes.
    smooth = ndimage.uniform_filter1d(c, 5, axis=0).clip(min=0)
    norm = np.linalg.norm(smooth, axis=1, keepdims=True)
    templates = np.array([np.roll(np.isin(np.arange(12), [0, third, 7]), root)
                          for third in (4, 3) for root in range(12)])
    similarity = smooth @ templates.T / np.maximum(norm*np.sqrt(3), 1e-9)
    labels = np.argmax(similarity, axis=1)
    labels[(norm[:,0] < norm.max()*.025) | (similarity.max(1) < .75)] = -1
    step = 1102/RATE
    edges = np.r_[0, np.flatnonzero(np.diff(labels))+1, len(labels)]
    for start, end in zip(edges, edges[1:]):
        label = labels[start]
        if label >= 0 and end-start >= 3:
            name = NAMES[label%12] + ("m" if label >= 12 else "")
            result["chords"].append([round(float(start*step),3),round(min(float(end*step),duration),3),name])
    return result


def melody(audio, tuning):
    """Normalized autocorrelation for a single pitched source. Keep unvoiced gaps."""
    windows = frames(audio, 1024, HOP)
    pitches = []
    gate = max(1e-5, np.max(np.abs(audio))*.004)
    for i in range(0, len(windows), 256):
        x = windows[i:i+256]
        x = x - x.mean(1, keepdims=True)
        ac = fft.irfft(np.abs(fft.rfft(x, 2048))**2)[:, :320]
        energy = np.cumsum(x*x, axis=1)
        den = energy[:, -1:] + energy[:, -1:-321:-1] - np.pad(energy[:, :319], ((0,0),(1,0)))
        nsdf = 2*ac / np.maximum(den, 1e-9)
        for curve, power in zip(nsdf, energy[:, -1]):
            peaks = signal.find_peaks(curve, height=.74)[0] if power > gate**2*1024 else []
            peaks = [p for p in peaks if p >= 7]
            if not peaks:
                pitches.append(0)
                continue
            threshold = .91*curve[peaks].max()
            p = next(p for p in peaks if curve[p] >= threshold)
            a,b,d = curve[p-1:p+2]
            lag = p + .5*(a-d)/min(a-2*b+d, -1e-8)
            pitches.append(round(69+12*np.log2(RATE/lag/tuning)))
    labels = ndimage.median_filter(pitches, size=3)
    edges = np.r_[0, np.flatnonzero(np.diff(labels))+1, len(labels)]
    return [[round(float(i*HOP/RATE),3), round(min(float(j*HOP/RATE),len(audio)/RATE),3),
             NAMES[n%12]+str(n//12-1)] for i,j in zip(edges,edges[1:])
            if (n:=labels[i]) and j-i >= 3]


def analyze(samples, tasks, tuning=None):
    mono = samples.mean(axis=1)
    if np.std(mono) < .1*np.std(samples):
        mono = samples[:,0]
    audio = signal.resample_poly(mono, 1, 4)
    result = {}
    if "tempo" in tasks:
        result.update(rhythm(audio))
    if "harmony" in tasks:
        result.update(harmony(audio, tuning))
    if "notes" in tasks:
        result["notes"] = melody(audio, tuning or result.get("tuning") or 440)
    return result
