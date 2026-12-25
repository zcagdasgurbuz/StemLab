import shutil
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from history import History, snapshot
from storage import Library
from track_edits import edit_tracks


class HistoryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.lib = Library(self.folder / "lib")
        self.addCleanup(self.lib.close)
        self.key = self.lib.create("Mix")
        self.audio = self.folder / "0.wav"
        sf.write(self.audio, np.zeros((1024, 2)), 44100)
        self.lib.add(self.key, [self.audio])
        self.tid = self.lib.tracks(self.key)[0]["id"]
        self.history = History()

    def step(self, direction="undo"):
        return self.history.step(self.lib, self.key, direction)

    def test_remove_last_track_and_branch(self):
        with self.history.record(self.lib, self.key, "delete"):
            edit_tracks(self.lib, self.key, [self.tid], "remove")
        self.assertFalse(self.lib.tracks(self.key))
        self.assertEqual(self.step(), "delete")
        self.assertEqual(self.lib.tracks(self.key)[0]["id"], self.tid)
        with self.assertRaises(ValueError):
            with self.history.record(self.lib, self.key, "failed"):
                edit_tracks(self.lib, self.key, [self.tid], "edit", "Invalid", "bad")
        self.assertEqual(self.history.labels()["redo"], "delete")
        with self.history.record(self.lib, self.key, "edit"):
            edit_tracks(self.lib, self.key, [self.tid], "edit", "New", "#336699")
        self.assertIsNone(self.step("redo"))
        self.step()
        self.assertIsNone(self.lib.tracks(self.key)[0]["color"])
        self.step("redo")
        row = self.lib.tracks(self.key)[0]
        self.assertEqual((row["name"], row["color"]), ("New", "#336699"))

    def test_group_and_split_restore_without_new_assets_or_operations(self):
        shutil.copyfile(self.audio, self.folder / "1.wav")
        before = snapshot(self.lib, self.key)
        with self.history.record(self.lib, self.key, "split"):
            a, b = self.lib.save_split(self.key, self.tid, self.folder,
                dict(model="fixture", sha256="0"*64, stems=["a", "b"]))
        split = snapshot(self.lib, self.key)
        with self.history.record(self.lib, self.key, "group"):
            self.lib.reorder(self.key, [self.tid, b, a], a, b)
        grouped = snapshot(self.lib, self.key)
        with self.history.record(self.lib, self.key, "remove"):
            edit_tracks(self.lib, self.key, [self.tid, b], "remove")
        self.assertIsNone(self.lib.tracks(self.key)[0]["group_id"])
        self.step()
        self.assertEqual(snapshot(self.lib, self.key), grouped)
        self.step()
        self.assertEqual(snapshot(self.lib, self.key), split)
        self.step()
        self.assertEqual(snapshot(self.lib, self.key), before)
        self.assertFalse(self.lib.tracks(self.key)[0]["is_source"])
        self.step("redo")
        self.step("redo")
        self.assertEqual(snapshot(self.lib, self.key), grouped)
        self.assertEqual(self.lib.db.execute("SELECT count(*) FROM operations").fetchone()[0], 2)
        self.assertEqual(self.lib.db.execute("SELECT count(*) FROM assets").fetchone()[0], 1)
        self.assertFalse(self.lib.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_slider_gesture_then_mute(self):
        live = [dict(gain=0, pan=0, mute=False, solo=False)]
        for token, changes in [(1, dict(gain=-3)), (1, dict(gain=-8)), (2, dict(mute=True))]:
            with self.history.record(self.lib, self.key, "mix", live, token):
                live = [dict(live[0], **changes)]
                self.lib.save(self.key, [self.tid], live)
        self.step()
        self.assertEqual(snapshot(self.lib, self.key)[0].gain, -8)
        self.assertFalse(snapshot(self.lib, self.key)[0].mute)
        self.step()
        self.assertEqual(snapshot(self.lib, self.key)[0].gain, 0)
        self.assertIsNone(self.step())
