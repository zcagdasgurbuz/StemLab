"""Serialize and verify one or more parts on a common sixteenth-note grid."""
from collections import defaultdict
from io import BytesIO
from math import isfinite
from pathlib import Path
from statistics import median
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


def _timeline(score, end, size):
    """Return leading rest lengths, measure count and tempo changes by bar."""
    bpm = _integer(score["tempo"], 20, 400)
    count = (end + size - 1) // size
    times = score.get("barTimes")
    if not times:
        return [], count, {}
    if (len(times) > 100001 or any(type(t) not in (int, float) or not isfinite(t)
                                  or not 0 <= t <= 86400 for t in times)
            or any(b <= a for a, b in zip(times, times[1:]))):
        raise ValueError("Invalid measure timing.")
    times = list(times)
    while len(times) <= count:
        times.append(times[-1] + size * 15 / bpm)
    count = len(times) - 1
    # Keep silence before the first detected downbeat. A fractional measure
    # gives the pickup its own meter instead of speeding up a whole bar.
    lead = round(times[0] * bpm / 15)
    full, remainder = divmod(lead, size)
    prefix = [size] * full + ([remainder] if remainder else [])
    changes = {}
    elapsed = 0.
    if lead:
        initial = min(400, max(20, round(lead * 15 / times[0])))
        if initial != bpm:
            changes[0] = initial
        elapsed = lead * 15 / initial

    # Use short runs of constant tempo to reject detector jitter. Carry the
    # integer BPM rounding error forward instead of accumulating song drift.
    i = 0
    previous = changes.get(0, bpm)
    while i < count:
        for j in range(min(i+8, count), i, -1):
            span = times[j] - elapsed
            rate = round(15 * size * (j-i) / span) if span > 0 else bpm
            rate = min(400, max(20, rate))
            period = 15 * size / rate
            if (abs(elapsed + (j-i)*period - times[j]) <= (.015 if j == count else .045)
                    and all(abs(elapsed + (k-i)*period - times[k]) <= .045 for k in range(i+1, j))):
                break
        if rate != previous:
            changes[len(prefix)+i] = rate
        previous = rate
        elapsed += (j-i)*period
        i = j
    return prefix, count, changes


def _duration(remaining, offset):
    """Prefer a single readable note over ties, keeping beat boundaries for syncopation."""
    for length in (16, 12, 8, 6, 4, 3, 2, 1):
        alignment = 4 if length >= 8 else 2 if length >= 4 else 1
        if length <= remaining and offset % alignment == 0:
            return length


def _write_part(m, track, events, normal_size, prefix, changes_by_bar):
    active = {}
    expected = []
    base = -sum(prefix)
    for i, measure in enumerate(track.measures):
        size = prefix[i] if i < len(prefix) else normal_size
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
            length = _duration(stop-t, t-base)
            dotted = length in (3, 6, 12)
            duration = m.Duration(value=(24 if dotted else 16)//length, isDotted=dotted)
            beat = m.Beat(voice, duration=duration, start=measure.header.start+(t-base)*240,
                          status=m.BeatStatus.normal if active else m.BeatStatus.rest)
            if track.number == 1 and t == base and i in changes_by_bar:
                beat.effect.mixTableChange = m.MixTableChange(
                    tempo=m.MixTableItem(changes_by_bar[i]), hideTempo=True)
            for string, fret in sorted(active.items()):
                kind = m.NoteType.normal if string in changes else m.NoteType.tie
                beat.notes.append(m.Note(beat, string=string, value=fret, type=kind))
            voice.beats.append(beat)
            expected.append(_signature(beat))
            t += length
        base += size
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
    prefix, count, changes = _timeline(score, end, size)
    pos = 960
    for i, length in enumerate(prefix + [size] * count):
        if i:
            song.newMeasure()
        header = song.measureHeaders[-1]
        header.number = i + 1
        header.start = pos
        pos += length * 240
        n, d = (num, den) if length == size else (length, 16)
        while d > den and n % 2 == 0:
            n, d = n // 2, d // 2
        header.timeSignature = m.TimeSignature(n, m.Duration(value=d))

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
        if kind == "staff":
            # The virtual string slots encode MIDI pitches, not the staff's register.
            # Explicitly set both clefs so the reader won't infer bass from slot 7.
            treble = track.channel.instrument in (22, 52, 53, 54) or median(
                n["midi"] for n in part["notes"]) >= 57
            track.clefTranspose = track.clefTransposeSecondary = 0 if treble else 12
        expected.append(_write_part(m, track, events, size, prefix, changes))

    buf = BytesIO()
    gp.write(song, buf, version=(5, 1, 0))
    buf.seek(0)
    parsed = gp.parse(buf)
    if (parsed.tempo != song.tempo or len(parsed.tracks) != len(parts)
            or len(parsed.measureHeaders) != len(song.measureHeaders)
            or any((a.timeSignature.numerator, a.timeSignature.denominator.value) !=
                   (b.timeSignature.numerator, b.timeSignature.denominator.value)
                   for a, b in zip(parsed.measureHeaders, song.measureHeaders))):
        raise ValueError("GP5 score verification failed. No file was saved.")
    for original, part, beats in zip(song.tracks, parsed.tracks, expected):
        if (_read_part(m, part) != beats or part.offset != original.offset
                or part.strings != original.strings or part.name != original.name
                or part.isPercussionTrack != original.isPercussionTrack
                or part.settings.tablature != original.settings.tablature
                or (original.clefTranspose is not None and
                    (part.clefTranspose, part.clefTransposeSecondary) !=
                    (original.clefTranspose, original.clefTransposeSecondary))
                or part.channel.channel != original.channel.channel
                or (not part.isPercussionTrack and part.channel.instrument != original.channel.instrument)
                or len(part.measures) != len(original.measures)):
            raise ValueError(f"GP5 verification failed for {original.name}. No file was saved.")
    return buf.getvalue()


def _signature(beat):
    change = beat.effect.mixTableChange
    return (beat.start, beat.duration.time, beat.status, change.tempo.value if change and change.tempo else None,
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
