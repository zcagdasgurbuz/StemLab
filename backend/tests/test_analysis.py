import sys
from pathlib import Path
import tempfile
from threading import Lock
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import wave

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import analysis
import transcription
import specialists
from neural_analysis import beat_map, chord_key, segments
from rhythm import regularize
from music_features import RATE, analyze, fit_tempo, classify
from projects import Library



class FeatureTests(unittest.TestCase):
    def test_polyphonic_events_keep_instrument_and_performed_times(self):
        def end(pitch, a, b, instrument):
            start = SimpleNamespace(pitch=pitch, start_time=a, instrument=instrument)
            return SimpleNamespace(start_event=start, end_time=b)
        events = [SimpleNamespace(completed=1), end(67, .125, .41, "violin"),
                  end(36, .7, .71, "drums"), end(40, .01, 4., "acoustic_guitar"),
                  end(50, 3., 4., "voice")]
        self.assertEqual(transcription.collect(events, 2.), [
            [.01, 2., "E2", "acoustic_guitar", 40],
            [.125, .41, "G4", "violin", 67],
            [.7, .71, "C2", "drums", 36]])

    def test_specialists_require_their_own_instrument(self):
        for key, instrument in (("some", "voice"), ("adtof", "drums")):
            transcription.validate_engine(key, instrument)
            self.assertEqual(transcription.variant(transcription.ENGINES[key]), key)
            with self.assertRaises(ValueError):
                analysis.run(None, "", "", ["notes"], {}, False, instrument="auto", variant=key)
        with patch.object(specialists, "PACKAGES", Path("missing-package-directory")):
            status = transcription.status()
            self.assertIn("Setup-Specialists", status["problems"]["some"])
            self.assertEqual(status["specialists"]["adtof"]["instrument"], "drums")

    def test_voice_refinement_discards_silence_and_octave_conflicts(self):
        self.assertEqual(specialists.refine_pitch(68., np.array([440., 0., 442., 438.])), 69)
        self.assertEqual(specialists.refine_pitch(68., np.array([440., 0., 0., 0.])), 68)
        self.assertEqual(specialists.refine_pitch(57., np.full(10, 440.)), 57)
        self.assertEqual(specialists.refine_pitch(61., np.zeros(0)), 61)

    def test_variant_validation(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp)
            (path / ".ready").touch()
            (path / "model.safetensors").write_bytes(b"123")
            (path / "config.json").write_text('{"dim":1536,"num_heads":24,"num_layers":48,"card":1395}')
            with patch.object(transcription, "PACKAGES", path), patch.object(transcription, "folder", return_value=path), \
                    patch.object(transcription.models, "PYTHON", Path(sys.executable)), \
                    patch.dict(transcription.VARIANTS, {k: (v[0], 3, v[2]) for k, v in transcription.VARIANTS.items()}):
                self.assertEqual(transcription.problem("large"), "")
                self.assertIn("config.json", transcription.problem("medium"))
                (path / "model.safetensors").write_bytes(b"1")
                self.assertIn("bytes", transcription.problem("large"))

    def test_invalid_instrument_rejected_before_worker(self):
        with self.assertRaises(ValueError):
            analysis.run(None, "", "", ["notes"], {}, False, instrument="bad")
        with self.assertRaises(ValueError):
            analysis.run(None, "", "", ["tempo"], {}, False, instrument="auto")

    def test_silence_has_no_pitch_or_tempo(self):
        self.assertEqual(analyze(np.zeros((44100*4, 2)), analysis.TASKS),
                         dict(tuning=None, chords=[], notes=[]))

    def test_tempo_from_onset_envelope(self):
        envelope = np.zeros(4000)
        envelope[np.round(np.arange(0, 3900, RATE/220)+13).astype(int)] = 1
        self.assertEqual(fit_tempo(envelope, 110), dict(bpm=120, offset=.13))

    def test_minor_chroma(self):
        c = np.zeros((30, 12))
        c[:, [4, 7, 11]] = 1
        result = classify(c, 441, 3)
        self.assertEqual(result["key"], "E minor")
        self.assertEqual(result["chords"][0][2], "Em")

    def test_beat_map_preserves_performance_timing(self):
        beats = [0.09, .61, 1.1, 1.6, 2.1, 2.61]
        result = beat_map(beats, [0.09, 2.1, 4.1], 3)
        self.assertEqual(result["bpm"], 120)
        self.assertEqual(result["beats"], beats)
        self.assertEqual(result["downbeats"], [0.09, 2.1])
        self.assertNotIn("bpm", beat_map([], [], 3))

    def test_extra_downbeats_and_skipped_beats_do_not_stretch_bars(self):
        beats = [0, 1, 2, 3, 4, 4.5, 5, 5.5, 6, 6.5, 7, 7.5, 8]
        raw = dict(beats=beats, downbeats=[0, 1, 2, 3, 4, 5, 7, 8], bpm=120)
        result = regularize(raw)
        self.assertEqual(result["downbeats"], [0, 2, 4, 6, 8])
        self.assertEqual(result["beats"], [i/2 for i in range(17)])
        self.assertEqual(len(raw["downbeats"]), 8)
        self.assertEqual(len(beats), 13)

    def test_valid_four_beat_tempo_change_is_unchanged(self):
        raw = dict(beats=[0, .5, 1, 1.5, 2, 2.75, 3.5, 4.25, 5],
                   downbeats=[0, 2, 5], bpm=96)
        self.assertIs(regularize(raw), raw)

    def test_chord_events_keep_gaps_and_end_at_audio_boundary(self):
        events = segments(np.array([0, 0, 1, 2, 2]), {0:"D:min7", 1:"N", 2:"C:maj7"}, .4)
        self.assertEqual([e[2] for e in events], ["Dm7", "Cmaj7"])
        self.assertLess(events[0][1], events[1][0])
        self.assertEqual(events[-1][1], .4)
        self.assertIsNone(chord_key(events))

    def test_settings(self):
        for overrides in ({"bpm": 0}, {"offset": -1}, {"tuning": float("nan")}, {"key": "invalid"}):
            with self.assertRaises(ValueError):
                analysis.validate(["tempo"], overrides)


class AnalysisPersistence(unittest.TestCase):
    def test_reliability_damaged_cache_recomputed(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.wav"
            with wave.open(str(path), "wb") as out:
                out.setparams((1, 2, 44100, 0, "NONE", ""))
                out.writeframes(bytes(88200))
            lib = Library(Path(folder) / "library")
            try:
                key = lib.make("Example", files=[path])
                lib.activate(key)
                tid = lib.tracks(key)[0]["id"]
                bridge = SimpleNamespace(_library=lib, _commands=Lock(), _key=key,
                                         _ids=[tid], _analysis_worker=None)
                with patch("analysis.subprocess.Popen") as worker:
                    worker.return_value.returncode = 0
                    worker.return_value.communicate.return_value = ('{"notes":[]}', "")
                    def run():
                        return analysis.run(bridge, key, tid, ["notes"], {}, False)
                    run()
                    cache, = (lib.folder(key) / "cache").glob("*.json")
                    for invalid in (b"{", b"null"):
                        cache.write_bytes(invalid)
                        self.assertFalse(run()["cached"])
                        self.assertTrue(run()["cached"])
                    self.assertEqual(worker.call_count, 3)
                    worker.return_value.returncode = 9
                    worker.return_value.communicate.return_value = ("", "")
                    with self.assertRaisesRegex(ValueError, "exited"):
                        analysis.run(bridge, key, tid, ["notes"], {}, False, force=True)
                    self.assertIsNone(bridge._analysis_worker)
                    worker.return_value.returncode = 0
                    def cancel_at_completion():
                        bridge._analysis_cancelled = True
                        return '{"notes":[123]}', ""
                    worker.return_value.communicate.side_effect = cancel_at_completion
                    with self.assertRaisesRegex(ValueError, "cancelled"):
                        analysis.run(bridge, key, tid, ["notes"], {}, False, force=True)
                    self.assertEqual(run()["data"][tid]["result"]["notes"], [])
            finally:
                lib.close()

    def test_cache_reference_and_project_deletion(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "silence.wav"
            with wave.open(str(path), "wb") as out:
                out.setparams((1, 2, 44100, 0, "NONE", ""))
                out.writeframes(bytes(88200))
            lib = Library(Path(folder) / "library")
            try:
                key = lib.create("test")
                lib.activate(key)
                lib.add(key, [path, path])
                first, second = [r["id"] for r in lib.tracks(key)]
                bridge = SimpleNamespace(_library=lib, _commands=Lock(), _key=key,
                                         _ids=[first, second], _analysis_worker=None)
                tasks = ["tempo", "notes"]
                def switch_during_analysis():
                    self.assertFalse(bridge._commands.locked())
                    with self.assertRaisesRegex(ValueError, "in progress"):
                        analysis.run(bridge, key, second, tasks, {}, False)
                    bridge._key, bridge._ids = lib.create("other"), []
                    return '{"notes":[]}', ""

                with patch("analysis.subprocess.Popen") as worker:
                    worker.return_value.communicate.side_effect = switch_during_analysis
                    worker.return_value.returncode = 0
                    analysis.run(bridge, key, first, ["notes"], {}, False)
                    self.assertIsNone(bridge._analysis_worker)
                    self.assertIn(first, analysis.summarize(lib.analysis_rows(key)))
                    self.assertFalse(analysis.summarize(lib.analysis_rows(bridge._key)))
                    bridge._key, bridge._ids = key, [first, second]
                result = analysis.run(bridge, key, first, tasks, {"bpm":120}, True)
                self.assertFalse(result["cached"])
                with patch("analysis.subprocess.Popen", side_effect=AssertionError):
                    result = analysis.run(bridge, key, second, tasks[::-1], {"bpm":90}, True)
                self.assertTrue(result["cached"])
                data = analysis.summarize(lib.analysis_rows(key))
                self.assertFalse(data[first]["reference"])
                self.assertEqual(data[first]["overrides"]["bpm"], 120)
                self.assertTrue(data[second]["reference"])
                self.assertEqual(data[second]["overrides"]["bpm"], 90)
                # A legacy selection on a stem should not displace the original.
                with lib.access(key, True) as doc:
                    for t in doc["tracks"]:
                        t["analysis"]["timing_mode"] = None
                legacy = analysis.summarize(lib.analysis_rows(key))
                self.assertTrue(legacy[first]["reference"])
                self.assertFalse(legacy[second]["reference"])
                self.assertEqual(legacy[second]["overrides"]["bpm"], 90)
                analysis.run(bridge, key, second, tasks, {"bpm":90}, False, independent=True)
                self.assertTrue(analysis.summarize(lib.analysis_rows(key))[second]["independent"])
                analysis.run(bridge, key, second, tasks, {"bpm":90}, True)
                self.assertEqual(analysis.summarize(lib.analysis_rows(key)), data)
                with patch("analysis.subprocess.Popen") as worker:
                    worker.return_value.returncode = 1
                    worker.return_value.communicate.return_value = ("", "")
                    with self.assertRaisesRegex(ValueError, "exited"):
                        analysis.run(bridge, key, first, tasks, {}, True, force=True)
                    self.assertEqual(analysis.summarize(lib.analysis_rows(key)), data)
                    worker.return_value.returncode = 0
                    worker.return_value.communicate.return_value = ('{"bpm":123}', "")
                    result = analysis.run(bridge, key, first, tasks, {"bpm":120}, False, force=True)
                    self.assertFalse(result["cached"])
                    self.assertEqual(result["data"][first]["result"]["bpm"], 123)
                    self.assertEqual(result["data"][second]["overrides"]["bpm"], 90)
                    self.assertEqual(worker.call_count, 2)
                with patch("analysis.transcription.problem", return_value=""), \
                        patch("analysis.subprocess.Popen") as worker:
                    worker.return_value.returncode = 0
                    worker.return_value.communicate.return_value = ('{"notes":[]}', "")
                    for instrument in ("acoustic_guitar", "voice", "voice"):
                        result = analysis.run(bridge, key, first, ["notes"], {}, False, instrument=instrument)
                        self.assertEqual(result["data"][first]["instrument"], instrument)
                    self.assertTrue(result["cached"])
                    self.assertEqual(worker.call_count, 2)
                    self.assertEqual(result["data"][first]["variant"], "large")
                    medium = analysis.run(bridge, key, first, ["notes"], {}, False,
                                          instrument="voice", variant="medium")
                    self.assertFalse(medium["cached"])
                    self.assertEqual(medium["data"][first]["variant"], "medium")
                    self.assertEqual(worker.call_count, 3)
                    for key_name, inst in (("some", "voice"), ("adtof", "drums")):
                        for cached in (False, True):
                            report = analysis.run(bridge, key, first, ["notes"], {}, False,
                                                  instrument=inst, variant=key_name)
                            self.assertEqual(report["cached"], cached)
                            self.assertEqual(report["data"][first]["variant"], key_name)
                    self.assertEqual(worker.call_count, 5)
                lib.set_deleted(key, True)
                self.assertTrue(lib.folder(key).is_dir())
                self.assertFalse(any(p["id"]==key for p in lib.projects()))
                lib.set_deleted(key, False)
                self.assertIn(first, analysis.summarize(lib.analysis_rows(key)))
            finally:
                lib.close()
