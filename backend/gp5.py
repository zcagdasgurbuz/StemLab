"""Serialize the exact sixteenth-note score shown in the tab view."""
from collections import defaultdict
from io import BytesIO
from pathlib import Path
import sys
import tempfile


def _integer(value, low, high):
    if type(value) is not int or not low <= value <= high:
        raise ValueError("Invalid guitar tab value.")
    return value


def _events(score):
    capo = _integer(score["capo"], 0, 12)
    tuning = [_integer(p, 24, 80) for p in score["tuning"]]
    if len(tuning) != 6 or not score["notes"]:
        raise ValueError("Expected a six-string guitar part with notes.")
    events = defaultdict(dict)
    until = [0] * 7
    for n in score["notes"]:
        string = _integer(n["string"], 1, 6)
        fret = _integer(n["fret"], 0, 24 - capo)
        start = _integer(n["tick"], until[string], 99999)
        end = _integer(n["end"], start + 1, 100000)
        if tuning[string - 1] + capo + fret != n["midi"]:
            raise ValueError("Fret and pitch disagree.")
        events[start][string] = fret
        events[end][string] = None
        until[string] = end
    return events, max(until)


def encode(score):
    events, end = _events(score)
    num = _integer(score["num"], 1, 12)
    den = score["den"]
    if type(den) is not int or den not in (4, 8):
        raise ValueError("Unsupported meter.")
    size = num * 16 // den
    # The portable launcher can use an isolated install alongside other tools.
    try:
        import guitarpro as gp
    except ModuleNotFoundError:
        packages = Path(__file__).resolve().parents[1] / "Cache/guitar-packages"
        if str(packages) not in sys.path:
            sys.path.append(str(packages))
        import guitarpro as gp
    m = gp.models
    song = m.Song(tempo=_integer(score["tempo"], 20, 400))
    track = song.tracks[0]
    track.name = "Guitar"
    track.channel.instrument = 25
    track.offset = score["capo"]
    track.strings = [m.GuitarString(i, pitch) for i, pitch in enumerate(score["tuning"], 1)]
    active = {}
    expected = []
    for base in range(0, end, size):
        if base:
            song.newMeasure()
        measure = track.measures[-1]
        header = measure.header
        header.number = base // size + 1
        header.start = 960 + base * 240
        header.timeSignature = m.TimeSignature(num, m.Duration(value=den))
        voice = measure.voices[0]
        t = base
        while t < base + size:
            changes = events.get(t, {})
            for string, fret in changes.items():
                if fret is None:
                    active.pop(string, None)
                else:
                    active[string] = fret
            stop = next((i for i in range(t+1, base+size) if i in events), base+size)
            length = next(k for k in (16, 8, 4, 2, 1) if k <= stop-t and (t-base) % k == 0)
            beat = m.Beat(voice, duration=m.Duration(value=16//length), start=960+t*240,
                          status=m.BeatStatus.normal if active else m.BeatStatus.rest)
            for string, fret in sorted(active.items()):
                kind = m.NoteType.normal if string in changes else m.NoteType.tie
                beat.notes.append(m.Note(beat, string=string, value=fret, type=kind))
            voice.beats.append(beat)
            expected.append(_signature(beat))
            t += length
    buf = BytesIO()
    gp.write(song, buf, version=(5, 1, 0))
    buf.seek(0)
    parsed = gp.parse(buf)
    part = parsed.tracks[0]
    # GP5 writes a placeholder zero for ties. PyGuitarPro 0.11 looks up
    # equal beats by value, which can select an earlier open-string tie.
    # Resolve each continuation from the preceding decoded beat instead.
    actual = []
    previous = {}
    for bar in part.measures:
        for beat in bar.voices[0].beats:
            for note in beat.notes:
                if note.type == m.NoteType.tie:
                    if note.string not in previous:
                        raise ValueError("Broken GP5 tie. No file was saved.")
                    note.value = previous[note.string]
            actual.append(_signature(beat))
            previous = {n.string: n.value for n in beat.notes}
    if (actual != expected or parsed.tempo != song.tempo or part.offset != track.offset
            or [s.value for s in part.strings] != score["tuning"]
            or len(part.measures) != len(track.measures)
            or any((h.timeSignature.numerator, h.timeSignature.denominator.value) != (num, den)
                   for h in parsed.measureHeaders)):
        raise ValueError("GP5 verification failed. No file was saved.")
    return buf.getvalue()


def _signature(beat):
    return (beat.start, beat.duration.time, beat.status,
            [(n.string, n.value, n.type) for n in beat.notes])


def save(path, score):
    path = Path(path)
    if path.suffix.lower() != ".gp5":
        raise ValueError("Choose a filename ending in .gp5.")
    data = encode(score)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        temp = Path(f.name)
    try:
        temp.write_bytes(data)
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
    return str(path)
