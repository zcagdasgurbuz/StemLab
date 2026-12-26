from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from history import History, snapshot
from mixer import RATE, Track
from section_moves import move_sections, merge_sections
from projects import Library


class MoveTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.lib = Library(root / "lib")
        self.addCleanup(self.lib.close)
        self.key = self.lib.create("Test")
        files = []
        for name, value, length in [("Other", .5, 90000), ("Drums", .2, 90000), ("Guitar", .1, 80000)]:
            files.append(root / (name+".wav"))
            sf.write(files[-1], np.full((length, 2), value), RATE, subtype="FLOAT")
        self.lib.add(self.key, files)
        ids = [r["id"] for r in self.lib.tracks(self.key)]
        self.source, self.drums, self.guitar = ids
        self.lib.reorder(self.key, ids, self.drums, self.source)
        self.lib.activate(self.key)
        self.lib.set_instrument(self.drums, "drums")
        self.tracks = {r["id"]: Track.read(self.lib.path(r["digest"])) for r in self.lib.tracks(self.key)}

    def test_move_and_undo_with_groups(self):
        before = snapshot(self.lib, self.key)
        history = History()
        with history.record(self.lib, self.key, "move sections"):
            selected = move_sections(self.lib, self.key, self.tracks, self.source, [
                dict(start=65500, end=90000, target=self.guitar),
                dict(start=0, end=20000, target=self.drums),
                dict(start=30000, end=41000, target=self.drums)])
        rows = self.lib.tracks(self.key)
        self.assertEqual([r["name"] for r in rows], ["Other", "Drums", "Guitar"])
        self.assertEqual(rows[0]["id"], selected)
        self.assertEqual(rows[1]["group_id"], selected)
        self.assertEqual(rows[1]["instrument"], "drums")
        other, drums, guitar = [Track.read(self.lib.path(r["digest"])).samples for r in rows]
        np.testing.assert_allclose(other[[0, 25000, 32000, 60000, -1], 0], [0, .5, 0, .5, 0])
        np.testing.assert_allclose(drums[[0, 25000, 32000, -1], 0], [.7, .2, .7, .2])
        np.testing.assert_allclose(guitar[[0, 70000, -1], 0], [.1, .6, .5])
        self.assertTrue(0 < other[65536, 0] < .5)
        np.testing.assert_allclose(other+drums+guitar, np.pad(self.tracks[self.guitar].samples,
                                   ((0, 10000), (0, 0)))+.7, atol=1e-6)
        after = snapshot(self.lib, self.key)
        history.step(self.lib, self.key, "undo")
        self.assertEqual(before, snapshot(self.lib, self.key))
        history.step(self.lib, self.key, "redo")
        self.assertEqual(after, snapshot(self.lib, self.key))

    def test_reject_invalid_ranges_before_writing(self):
        before = snapshot(self.lib, self.key)
        for start, end, target in [(-1, 20, self.drums), (5, 5, self.drums), (10, 90001, self.guitar),
                                   (0, 10, self.source), (0, 10, "missing"), (99, 110, self.guitar)]:
            with self.assertRaises(ValueError):
                move_sections(self.lib, self.key, self.tracks, self.source,
                              [dict(start=start, end=end, target=target), dict(start=100, end=200, target=self.drums)])
        self.assertEqual(before, snapshot(self.lib, self.key))

    def merge(self, mode, extra=None):
        sections = [dict(source=self.source, start=1000, end=32000),
                    dict(source=self.source, start=32000, end=67000),
                    dict(source=self.guitar, start=64000, end=74000)]
        return merge_sections(self.lib, self.key, self.tracks, sections+(extra or []), "Solo", mode)

    def test_copy_and_move_sections(self):
        before = snapshot(self.lib, self.key)
        history = History()
        for mode in ("copy", "move"):
            with self.subTest(mode=mode):
                with history.record(self.lib, self.key, "merge sections"):
                    selected = self.merge(mode)
                rows = self.lib.tracks(self.key)
                self.assertEqual([r["name"] for r in rows], ["Other", "Drums", "Guitar", "Solo"])
                self.assertEqual(rows[-1]["id"], selected)
                self.assertEqual(rows[-1]["mute"], mode == "copy")
                self.assertEqual(rows[1]["group_id"], rows[0]["id"])
                other, _, guitar, merged = [Track.read(self.lib.path(r["digest"])).samples for r in rows]
                self.assertEqual(len(merged), 90000)
                self.assertEqual(len(guitar), 80000)
                np.testing.assert_allclose(merged[[0, 2000, 32000, 65536, 70000, 80000], 0], [0, .5, .5, .6, .1, 0])
                if mode == "copy":
                    self.assertEqual(before, snapshot(self.lib, self.key)[:-1])
                else:
                    np.testing.assert_allclose(other[2000:66000], 0)
                    np.testing.assert_allclose(guitar[65000:73000], 0)
                    combined = other + np.pad(guitar, ((0, 10000), (0, 0))) + merged
                    original = .5 + np.pad(self.tracks[self.guitar].samples, ((0, 10000), (0, 0)))
                    np.testing.assert_allclose(combined, original, atol=1e-6)
                after = snapshot(self.lib, self.key)
                history.step(self.lib, self.key, "undo")
                self.assertEqual(before, snapshot(self.lib, self.key))
                history.step(self.lib, self.key, "redo")
                self.assertEqual(after, snapshot(self.lib, self.key))
                history.step(self.lib, self.key, "undo")

    def test_bad_merge_does_not_change_project(self):
        before = snapshot(self.lib, self.key)
        for part in [dict(source=self.source, start=500, end=1500),
                     dict(source=self.guitar, start=78000, end=85000),
                     dict(source="absent", start=500, end=1500)]:
            with self.assertRaises(ValueError):
                self.merge("move", [part])
        with self.assertRaises(ValueError):
            self.merge("unknown")
        self.assertEqual(before, snapshot(self.lib, self.key))
