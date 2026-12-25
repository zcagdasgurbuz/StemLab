import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import gp5


def fixture():
    return dict(tempo=120, num=6, den=8, capo=2, tuning=[64, 59, 55, 50, 45, 38],
                notes=[dict(string=6, fret=0, midi=40, tick=2, end=17),
                       dict(string=2, fret=3, midi=64, tick=2, end=6),
                       dict(string=2, fret=5, midi=66, tick=6, end=10),
                       dict(string=1, fret=10, midi=76, tick=40, end=42)])


class ExportTests(unittest.TestCase):
    def test_ties_chords_and_silent_measure(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "part.gp5"
            gp5.save(path, fixture())
            import guitarpro as gp
            song = gp.parse(str(path))
        part = song.tracks[0]
        self.assertEqual(song.tempo, 120)
        self.assertEqual(part.offset, 2)
        self.assertEqual(part.strings[-1].value, 38)
        self.assertEqual(len(part.measures), 4)
        for bar in part.measures:
            self.assertEqual(sum(b.duration.time for b in bar.voices[0].beats), 2880)
        self.assertEqual(part.measures[1].voices[0].beats[0].notes[0].type, gp.models.NoteType.tie)
        self.assertFalse(any(b.notes for b in part.measures[2].voices[0].beats))
        attacks = [(b.start, n.string, n.value) for bar in part.measures for b in bar.voices[0].beats
                   for n in b.notes if n.type == gp.models.NoteType.normal]
        self.assertEqual(attacks, [(1440, 2, 3), (1440, 6, 0), (2400, 2, 5), (10560, 1, 10)])

    def test_open_string_tie_before_fretted_tie_in_same_bar(self):
        score = fixture()
        score["notes"] = [dict(string=2, fret=0, midi=61, tick=1, end=3),
                          dict(string=2, fret=2, midi=63, tick=3, end=5)]
        self.assertTrue(gp5.encode(score))

    def test_shared_bars_programs_percussion_and_staff(self):
        guitar = fixture()
        bass = dict(name="Bass", kind="bass", program=33, tuning=[43, 38, 33, 28], capo=0,
                    notes=[dict(string=4, fret=0, midi=28, tick=12, end=16)])
        vocal = dict(name="Voice", kind="staff", program=53, tuning=[28]*7, capo=0,
                     notes=[dict(string=1, fret=36, midi=64, tick=24, end=36)])
        drums = dict(name="Kit", kind="drums", program=0, tuning=[0]*7, capo=0,
                     notes=[dict(string=i, fret=p, midi=p, tick=12, end=13)
                            for i, p in enumerate([36, 42], 1)])
        data = gp5.encode(dict(tempo=120, num=6, den=8, parts=[guitar, bass, vocal, drums]))
        import guitarpro as gp
        from io import BytesIO
        song = gp.parse(BytesIO(data))
        self.assertEqual([len(t.measures) for t in song.tracks], [4]*4)
        self.assertEqual([t.channel.channel for t in song.tracks], [0, 1, 2, 9])
        self.assertEqual([t.settings.tablature for t in song.tracks], [True, True, False, False])
        self.assertTrue(song.tracks[-1].isPercussionTrack)
        self.assertEqual(song.tracks[2].measures[2].voices[0].beats[0].notes[0].realValue, 64)
        for part in song.tracks[1:]:
            self.assertTrue(all(not b.notes for b in part.measures[0].voices[0].beats))
            self.assertTrue(all(not b.notes for b in part.measures[3].voices[0].beats))

    def test_performance_timing_adds_pickup_and_preserves_trailing_rest(self):
        from io import BytesIO
        score = dict(fixture(), num=4, den=4, barTimes=[1.25, 3.25, 5.25, 8.25, 11.25])
        data = gp5.encode(score)
        import guitarpro as gp
        song = gp.parse(BytesIO(data))
        bars = song.tracks[0].measures
        self.assertEqual(len(bars), 5)
        self.assertEqual(bars[0].header.timeSignature.numerator, 5)
        self.assertEqual(bars[0].header.timeSignature.denominator.value, 8)
        self.assertFalse(any(b.notes for b in bars[-1].voices[0].beats))
        seconds, tempo = 0, song.tempo
        for bar, expected in zip(bars, score["barTimes"]):
            for beat in bar.voices[0].beats:
                if beat.effect.mixTableChange:
                    tempo = beat.effect.mixTableChange.tempo.value
                seconds += beat.duration.time / 960 * 60 / tempo
            self.assertAlmostEqual(seconds, expected)

    def test_harmonica_uses_treble_and_dotted_rhythm_without_changing_pitch(self):
        from io import BytesIO
        harp = dict(name="Harmonica", kind="staff", program=22, tuning=[28, 28, 28, 21, 21, 12, 0],
                    capo=0, notes=[dict(string=1, fret=48, midi=76, tick=2, end=8)])
        data = gp5.encode(dict(tempo=128, num=4, den=4, parts=[harp]))
        import guitarpro as gp
        track = gp.parse(BytesIO(data)).tracks[0]
        self.assertEqual((track.clefTranspose, track.clefTransposeSecondary), (0, 0))
        sounding = [b for b in track.measures[0].voices[0].beats if b.notes]
        self.assertEqual(len(sounding), 1)
        self.assertTrue(sounding[0].duration.isDotted)
        self.assertEqual(sounding[0].duration.time, 1440)
        self.assertEqual(sounding[0].notes[0].realValue, 76)

    def test_invalid_overlap_preserves_destination(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "part.gp5"
            path.write_bytes(b"previous")
            score = fixture()
            score["notes"][2]["tick"] = 5
            with self.assertRaises(ValueError):
                gp5.save(path, score)
            self.assertEqual(path.read_bytes(), b"previous")
