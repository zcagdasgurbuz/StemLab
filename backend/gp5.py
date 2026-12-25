"""Serialize and verify one or more parts on a common sixteenth-note grid."""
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
    kind = score.get("kind", "guitar")
    strings = {"guitar": (6,), "bass": (4, 5), "staff": (7,), "drums": (7,)}
    if kind not in strings or len(score["tuning"]) not in strings[kind] or not score["notes"]:
        raise ValueError("Invalid or empty GP5 part.")
    fretted = kind in ("guitar", "bass")
    capo = _integer(score["capo"], 0, 12 if fretted else 0)
    tuning = [_integer(p, 12 if fretted else 0, 80) for p in score["tuning"]]
    events = defaultdict(dict)
    until = [0] * (len(tuning) + 1)
    for n in score["notes"]:
        string = _integer(n["string"], 1, len(tuning))
        fret = _integer(n["fret"], 0, 24 - capo if fretted else 99)
        start = _integer(n["tick"], until[string], 99999)
        end = _integer(n["end"], start + 1, 100000)
        if tuning[string - 1] + capo + fret != _integer(n["midi"], 0, 127):
            raise ValueError("Fret and pitch disagree.")
        events[start][string] = fret
        events[end][string] = None
        until[string] = end
    return events, max(until)


def _write_part(m, track, events, size):
    active = {}
    expected = []
    for i, measure in enumerate(track.measures):
        base = i * size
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
    return expected


def _read_part(m, part):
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
    return actual


def encode(score):
    parts = score.get("parts", [score])
    if not 1 <= len(parts) <= 64:
        raise ValueError("Choose between 1 and 64 parts.")
    timelines = [_events(part) for part in parts]
    end = max(last for _, last in timelines)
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
    song.tracks.clear()
    for base in range(0, end, size):
        if base:
            song.newMeasure()
        header = song.measureHeaders[-1]
        header.number = base // size + 1
        header.start = 960 + base * 240
        header.timeSignature = m.TimeSignature(num, m.Duration(value=den))

    channels = iter(i for i in range(64) if i % 16 != 9)
    percussion = iter(range(9, 64, 16))
    expected = []
    for index, (part, (events, _)) in enumerate(zip(parts, timelines), 1):
        kind = part.get("kind", "guitar")
        drums = kind == "drums"
        channel = next(percussion if drums else channels, None)
        if channel is None:
            raise ValueError("GP5 supports up to 4 drum parts and 60 melodic parts.")
        # GP5 track names use a fixed 40-byte field.
        name = part.get("name", "Guitar").strip().encode("cp1252", "replace")[:40].decode("cp1252")
        track = m.Track(song, number=index, name=name or f"Track {index}")
        song.tracks.append(track)
        track.isPercussionTrack = drums
        track.settings.tablature = kind in ("guitar", "bass")
        track.port = channel // 16 + 1
        track.channel = m.MidiChannel(channel=channel, effectChannel=channel,
                                      instrument=0 if drums else _integer(part.get("program", 25), 0, 127))
        track.offset = part["capo"]
        track.strings = [m.GuitarString(i, pitch) for i, pitch in enumerate(part["tuning"], 1)]
        if not track.settings.tablature:
            track.fretCount = 99
        expected.append(_write_part(m, track, events, size))

    buf = BytesIO()
    gp.write(song, buf, version=(5, 1, 0))
    buf.seek(0)
    parsed = gp.parse(buf)
    if (parsed.tempo != song.tempo or len(parsed.tracks) != len(parts)
            or len(parsed.measureHeaders) != len(song.measureHeaders)
            or any((h.timeSignature.numerator, h.timeSignature.denominator.value) != (num, den)
                   for h in parsed.measureHeaders)):
        raise ValueError("GP5 score verification failed. No file was saved.")
    for original, part, beats in zip(song.tracks, parsed.tracks, expected):
        if (_read_part(m, part) != beats or part.offset != original.offset
                or part.strings != original.strings or part.name != original.name
                or part.isPercussionTrack != original.isPercussionTrack
                or part.settings.tablature != original.settings.tablature
                or part.channel.channel != original.channel.channel
                or (not part.isPercussionTrack and part.channel.instrument != original.channel.instrument)
                or len(part.measures) != len(original.measures)):
            raise ValueError(f"GP5 verification failed for {original.name}. No file was saved.")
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
