"""Derive a notation grid from the saved detector output without rewriting it."""
from statistics import median


def regularize(result):
    """Repair mixed half-time and full-time detections on the default 4/4 grid."""
    bars = result.get("downbeats") or []
    beats = result.get("beats") or []
    bpm = result.get("bpm")
    if len(bars) < 3 or len(beats) < 5 or not bpm:
        return result
    step = 60 / bpm
    spans = [b-a for a, b in zip(bars, bars[1:])]
    gaps = [b-a for a, b in zip(beats, beats[1:])]
    # Keep reliable four-beat bars intact, including genuine tempo changes.
    indices = {t: i for i, t in enumerate(beats)}
    counts = [indices[b]-indices[a] for a, b in zip(bars, bars[1:])
              if a in indices and b in indices]
    if len(counts) == len(spans) and all(n == 4 for n in counts):
        return result

    # Infer the base pulse from both single beats and skipped beats. Use
    # measured endpoints for subdivisions so local rubato does not cause drift.
    candidates = [gap / round(gap / step) for gap in gaps
                  if .7 <= gap / step <= 4.25 and abs(gap/step-round(gap/step)) < .25]
    if not candidates:
        return result
    step = median(candidates)
    pulse = [bars[0]]
    for t in beats:
        gap = t - pulse[-1]
        if gap < .55 * step:
            continue
        n = max(1, round(gap / step))
        if len(pulse) + n > 100000:
            return result
        a = pulse[-1]
        pulse.extend(round(a + gap*j/n, 5) for j in range(1, n+1))
    if len(pulse) < 5:
        return result
    downbeats = pulse[::4]
    # Full measures give a more precise BPM than a quantized single beat.
    period = median(b-a for a, b in zip(downbeats, downbeats[1:])) / 4
    return dict(result, beats=pulse, downbeats=downbeats, bpm=round(60/period, 1),
                offset=downbeats[0], repaired=True)
