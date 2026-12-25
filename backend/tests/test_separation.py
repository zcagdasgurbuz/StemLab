import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mixer import Mixer, RATE, Track
from separation import separate
from storage import Library


class SeparationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.source = self.folder / "input.wav"
        self.model = dict(stems=["left", "right"], record=dict(runtime=dict(chunk_size_samples=16)))

    def run_job(self, infer, names, progress=lambda *args: None):
        return separate(infer, self.model, self.source, self.folder, names, progress)

    def test_overlap_edges_and_selected_output(self):
        for length in (1, 7, 8, 9, 32, 41):
            with self.subTest(length=length):
                data = np.zeros((length, 2), dtype="float32")
                data[0, 0] = data[-1, 1] = 1
                data[length//2] = [.25, -.5]
                sf.write(self.source, data, RATE, subtype="FLOAT")
                steps = []
                count = self.run_job(lambda x: np.stack([x.T, x.T/2]), ["right"],
                                     lambda i, n: steps.append((i, n)))
                self.assertEqual(length, count)
                out, rate = sf.read(self.folder / "0.wav")
                self.assertEqual(rate, RATE)
                np.testing.assert_allclose(out, data/2, atol=1e-6)
                self.assertFalse((self.folder / "1.wav").exists())
                self.assertEqual(steps[-1], (len(steps), len(steps)))

    def test_invalid_output(self):
        sf.write(self.source, np.zeros(20), RATE)
        for names in ([], ["missing"], ["left", "left"]):
            with self.assertRaises(ValueError):
                self.run_job(None, names)
        with self.assertRaisesRegex(ValueError, "dimensions"):
            self.run_job(lambda x: x, ["left"])
        with self.assertRaisesRegex(ValueError, "Invalid audio"):
            self.run_job(lambda x: np.full((2, 2, 16), np.nan), ["left"])

    def test_split_preserves_live_mix(self):
        sf.write(self.source, np.zeros(20), RATE)
        t = Track.read(self.source)
        m = Mixer()
        m.load([t], [dict(mute=False, solo=True, gain=-4, pan=0)])
        m.transport(True, 7)
        routes = m.routes
        m.replace_source(0, [t])
        self.assertIsNot(routes, m.routes)
        self.assertEqual((m.frame, m.playing), (7, True))
        self.assertTrue(m.settings[0]["mute"])
        self.assertFalse(m.settings[0]["solo"])
        self.assertEqual(m.settings[1], dict(mute=False, solo=True, gain=-4, pan=0))
        routes = m.routes
        m.reorder([1, 0])
        self.assertIs(routes, m.routes)
        self.assertTrue(m.settings[0]["solo"])
        self.assertEqual(m.settings[0]["gain"], -4)

    def test_middle_split_keeps_sibling_settings_aligned(self):
        sf.write(self.source, np.zeros(20), RATE)
        tracks = [Track.read(self.source, name) for name in ("source", "guitar", "piano")]
        mixer = Mixer()
        mixer.load(tracks, [dict(gain=g, pan=0, mute=False, solo=False) for g in (-1,-2,-3)])
        settings = mixer.replace_source(1, [Track.read(self.source, "lead")])
        self.assertEqual([t.name for t in mixer.tracks], ["source", "guitar", "lead", "piano"])
        self.assertEqual([s["gain"] for s in settings], [-1,-2,-2,-3])
        self.assertEqual([s["mute"] for s in settings], [False, True, False, False])

    def test_recursive_storage_and_missing_output(self):
        sf.write(self.source, np.zeros(20), RATE)
        lib = Library(self.folder / "library")
        self.addCleanup(lib.close)
        key = lib.create("Mix")
        lib.add(key, [self.source])
        parent = lib.tracks(key)[0]["id"]
        self.run_job(lambda x: np.stack([x.T, x.T]), ["left"])
        meta = dict(model="test", sha256="a"*64, stems=["left"])
        for _ in range(2):
            child, = lib.save_split(key, parent, self.folder, meta)
            link = lib.db.execute("""SELECT a.track_id FROM operation_tracks a
                JOIN operation_tracks b USING(operation_id)
                WHERE a.direction='in' AND b.direction='out' AND b.track_id=?""", (child,))
            self.assertEqual(link.fetchone()[0], parent)
            parent = child
        with self.assertRaises(FileNotFoundError):
            lib.save_split(key, parent, self.folder, dict(meta, stems=["left", "right"]))
        self.assertEqual([r["parent_name"] for r in lib.tracks(key)], [None, "input", "Left"])
        self.assertEqual([r["is_source"] for r in lib.tracks(key)], [1, 1, 0])
        self.assertEqual([r["mute"] for r in lib.tracks(key)], [1, 1, 0])
