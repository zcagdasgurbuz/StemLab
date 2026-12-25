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
from music_features import RATE, analyze, fit_tempo, classify
from storage import Library
from storage_usage import trash_plan, purge_trash


class FeatureTests(unittest.TestCase):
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

    def test_settings(self):
        for overrides in ({"bpm": 0}, {"offset": -1}, {"tuning": float("nan")}, {"key": "invalid"}):
            with self.assertRaises(ValueError):
                analysis.validate(["tempo"], overrides)


class AnalysisPersistence(unittest.TestCase):
    def test_cache_reference_and_project_deletion(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "silence.wav"
            with wave.open(str(path), "wb") as out:
                out.setparams((1, 2, 44100, 0, "NONE", ""))
                out.writeframes(bytes(88200))
            lib = Library(Path(folder) / "library")
            try:
                analysis.init(lib.db)
                key = lib.create("test")
                lib.add(key, [path, path])
                first, second = [r["id"] for r in lib.tracks(key)]
                bridge = SimpleNamespace(_library=lib, _commands=Lock(), _key=key,
                                         _ids=[first, second], _analysis_worker=None)
                tasks = ["tempo", "notes"]
                result = analysis.run(bridge, key, first, tasks, {"bpm":120}, True)
                self.assertFalse(result["cached"])
                with patch("analysis.subprocess.Popen", side_effect=AssertionError):
                    result = analysis.run(bridge, key, second, tasks[::-1], {"bpm":90}, True)
                self.assertTrue(result["cached"])
                data = analysis.view(lib.db, key)
                self.assertFalse(data[first]["reference"])
                self.assertEqual(data[first]["overrides"]["bpm"], 120)
                self.assertTrue(data[second]["reference"])
                self.assertEqual(data[second]["overrides"]["bpm"], 90)
                lib.set_deleted(key, True)
                purge_trash(lib, key, trash_plan(lib, key)[0])
                for table in ("track_analysis", "analysis_cache"):
                    self.assertEqual(lib.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
            finally:
                lib.close()
