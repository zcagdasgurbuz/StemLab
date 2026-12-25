import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import sys
import tempfile
import unittest
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from storage import Library, uid


class StorageTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.root = self.folder / "library"
        self.lib = Library(self.root)
        self.addCleanup(self.lib.close)
        self.key = self.lib.create("First")
        self.audio = self.folder / "source.wav"
        with wave.open(str(self.audio), "wb") as stream:
            stream.setparams((1, 2, 44100, 0, "NONE", ""))
            stream.writeframes(bytes(1024))

    def test_instrument_is_per_track_and_survives_reopening(self):
        self.lib.add(self.key, [self.audio])
        other = self.lib.create("Another")
        self.lib.add(other, [self.audio])
        track = self.lib.tracks(self.key)[0]["id"]
        self.lib.set_instrument(track, "harmonica")
        self.lib.close()
        self.lib = Library(self.root)
        self.addCleanup(self.lib.close)
        self.assertEqual(self.lib.tracks(self.key)[0]["instrument"], "harmonica")
        self.assertIsNone(self.lib.tracks(other)[0]["instrument"])
        self.lib.set_instrument(track, "")
        self.assertIsNone(self.lib.tracks(self.key)[0]["instrument"])

    def test_trash_preserves_track_and_shared_asset(self):
        other = self.lib.create("Second")
        for key in (self.key, other):
            self.lib.add(key, [self.audio])
        original = self.lib.tracks(self.key)[0]
        self.lib.set_deleted(self.key, True)
        self.assertEqual([p["id"] for p in self.lib.projects()], [other])
        self.assertEqual(self.lib.trash(), [dict(id=self.key, name="First")])
        with self.assertRaises(ValueError):
            self.lib.set_deleted(self.key, True)
        self.assertTrue(self.lib.path(original["digest"]).exists())
        self.lib.set_deleted(self.key, False)
        self.assertFalse(self.lib.trash())
        self.assertEqual(self.lib.tracks(self.key)[0], original)

    def test_reorder_preserves_identity_and_rejects_duplicates(self):
        self.lib.add(self.key, [self.audio, self.audio, self.audio])
        a, b, c = [r["id"] for r in self.lib.tracks(self.key)]
        self.lib.reorder(self.key, [c, a, b])
        with self.assertRaises(ValueError):
            self.lib.reorder(self.key, [b, b, c])
        self.assertEqual([r["id"] for r in self.lib.tracks(self.key)], [c, a, b])

    def test_shared_bytes_independent_controls(self):
        other = self.lib.create("Second")
        copy = self.folder / "copy.wav"
        shutil.copyfile(self.audio, copy)
        self.lib.add(self.key, [self.audio])
        self.lib.add(other, [copy])
        self.lib.add(self.key, [copy])
        rows = self.lib.tracks(self.key)
        self.assertEqual(len(list((self.root / "objects").glob("*/*"))), 1)
        self.assertTrue(rows[1]["mute"])
        self.assertNotEqual(rows[0]["id"], rows[1]["id"])
        self.assertEqual(rows[0]["digest"], hashlib.sha256(copy.read_bytes()).hexdigest())
        self.lib.save(self.key, [r["id"] for r in rows],
                      [dict(gain=-3, pan=.5, mute=False, solo=True)]*2)
        self.assertFalse(self.lib.tracks(other)[0]["solo"])
        self.assertEqual(self.lib.tracks(self.key)[0]["gain_db"], -3)
        self.assertEqual(copy.read_bytes(), self.lib.path(rows[0]["digest"]).read_bytes())

    def test_transaction_rollback_and_retry(self):
        self.lib.db.execute("""CREATE TRIGGER fail BEFORE INSERT ON tracks
                             BEGIN SELECT RAISE(ABORT,'simulated failure'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.lib.add(self.key, [self.audio])
        self.assertFalse(self.lib.tracks(self.key))
        self.assertFalse(self.lib.db.execute("SELECT * FROM assets").fetchall())
        self.assertFalse(list(self.lib.staging.iterdir()))
        self.lib.db.execute("DROP TRIGGER fail")
        self.lib.add(self.key, [self.audio])
        self.assertEqual(len(self.lib.tracks(self.key)), 1)

    def test_refuse_damaged_object(self):
        self.lib.add(self.key, [self.audio])
        row = self.lib.tracks(self.key)[0]
        self.lib.path(row["digest"]).write_bytes(b"broken")
        with self.assertRaises(ValueError):
            self.lib.add(self.key, [self.audio])
        self.assertEqual(len(self.lib.tracks(self.key)), 1)
        self.assertFalse(list(self.lib.staging.iterdir()))

    def test_nested_split_and_manual_groups_keep_separate_history(self):
        lib, key = self.lib, self.key
        lib.add(key, [self.audio, self.audio])
        source, other = [r["id"] for r in lib.tracks(key)]
        for i in range(2):
            shutil.copyfile(self.audio, self.folder / f"{i}.wav")

        def split(parent, *names):
            meta = dict(stems=names, model="fixture", sha256="a"*64)
            return lib.save_split(key, parent, self.folder, meta)

        def order():
            return [r["id"] for r in lib.tracks(key)]

        guitar, piano = split(source, "guitar", "piano")
        lead, rhythm = split(guitar, "lead", "rhythm")
        self.assertEqual(order(), [source, guitar, lead, rhythm, piano, other])
        # Nest a whole branch under its previous sibling.
        ids = [source, piano, guitar, lead, rhythm, other]
        lib.reorder(key, ids, guitar, piano)
        self.assertEqual(order(), ids)
        self.assertEqual(lib.tracks(key)[2]["group_id"], piano)
        self.assertEqual(lib.tracks(key)[2]["parent_name"], "source")
        with self.assertRaises(ValueError):
            lib.reorder(key, ids, piano, lead)
        with self.assertRaises(ValueError):
            lib.reorder(key, [source, piano, guitar, lead, other, rhythm])
        self.assertEqual(order(), ids)
        lib.reorder(key, ids, guitar, None)
        self.assertIsNone(lib.tracks(key)[2]["group_id"])
        extra, = split(guitar, "extra")
        self.assertEqual(order(), [source, piano, guitar, extra, lead, rhythm, other])
        self.assertFalse(lib.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_legacy_links_survive_restart(self):
        folder = self.folder / "Audio"
        folder.mkdir()
        key, a, b = uid(), uid(), uid()
        for tid in [a, b]:
            shutil.copyfile(self.audio, folder / (tid+".wav"))
        path = self.folder / (key+".json")
        path.write_text(json.dumps(dict(id=key, tracks=[
            dict(id=a, name="Original", mute=True),
            dict(id=b, name="Other", parent=a, via="External", pan=-25)])))
        self.lib.legacy(path)
        self.lib.close()
        lib = Library(self.root)
        self.addCleanup(lib.close)
        self.assertEqual(lib.legacy(path), key)
        self.assertEqual(lib.projects()[0]["id"], key)
        self.assertEqual(len(lib.tracks(key)), 2)
        self.assertEqual(lib.tracks(key)[1]["pan"], -.25)
        self.assertEqual(lib.db.execute("SELECT track_id FROM operation_tracks WHERE direction='in'").fetchone()[0], a)
        self.assertFalse(lib.db.execute("PRAGMA foreign_key_check").fetchall())

    def test_invalid_project_and_competing_writer(self):
        with self.assertRaises(RuntimeError):
            Library(self.root)
        with self.assertRaises(ValueError):
            self.lib.create(" first ")
        with self.assertRaises(ValueError):
            self.lib.save(self.key, ["unknown"], [])
        self.lib.db.execute("PRAGMA user_version=77")
        self.lib.close()
        with self.assertRaises(RuntimeError):
            Library(self.root)


if __name__ == "__main__":
    unittest.main()
