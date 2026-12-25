import sys
from pathlib import Path
import tempfile
import unittest
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from storage import Library
from storage_usage import inventory, cleanup, identity, trash_plan, purge_trash
from history import History
from track_edits import edit_tracks


class StorageUsageTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.lib = Library(root / "library")
        self.addCleanup(self.lib.close)
        self.key = self.lib.create("First")
        self.source = root / "source.wav"
        with wave.open(str(self.source), "wb") as stream:
            stream.setparams((1, 2, 44100, 0, "NONE", ""))
            stream.writeframes(bytes(1024))
        self.size = self.source.stat().st_size
        self.lib.add(self.key, [self.source])
        row = self.lib.tracks(self.key)[0]
        self.track, self.digest = row["id"], row["digest"]
        self.path = self.lib.path(self.digest)
        self.preview = {self.digest: identity(self.path)}

    def test_shared_and_trash(self):
        second = self.lib.create("Second")
        self.lib.add(second, [self.source, self.source])
        self.lib.set_deleted(second, True)
        usage = inventory(self.lib)
        self.assertEqual(usage["assets"][0]["status"], "Active")
        self.assertEqual(usage["audio"], self.size)
        self.assertEqual(usage["saved"], self.size * 2)
        self.assertEqual([p["shared"] for p in usage["projects"]], [self.size]*2)
        edit_tracks(self.lib, self.key, [self.track], "remove")
        self.assertEqual(inventory(self.lib)["assets"][0]["status"], "Trash only")
        with self.assertRaises(ValueError):
            cleanup(self.lib, self.preview)
        self.assertTrue(self.path.exists())

    def test_undo_and_redo(self):
        history = History()
        with history.record(self.lib, self.key, "remove"):
            edit_tracks(self.lib, self.key, [self.track], "remove")
        with self.assertRaises(ValueError):
            cleanup(self.lib, self.preview)
        history.step(self.lib, self.key, "undo")
        self.assertEqual(self.lib.tracks(self.key)[0]["digest"], self.digest)
        history = History()
        edit_tracks(self.lib, self.key, [self.track], "remove")
        with history.record(self.lib, self.key, "add"):
            self.lib.add(self.key, [self.source])
        history.step(self.lib, self.key, "undo")
        with self.assertRaises(ValueError):
            cleanup(self.lib, self.preview)
        history.step(self.lib, self.key, "redo")
        self.assertTrue(self.path.exists())

    def test_upstream_input_retained(self):
        with wave.open(str(self.source.with_name("0.wav")), "wb") as stream:
            stream.setparams((1, 2, 44100, 0, "NONE", ""))
            stream.writeframes(bytes(2048))
        self.lib.save_split(self.key, self.track, self.source.parent, dict(stems=["child"], model="test"))
        edit_tracks(self.lib, self.key, [self.track], "remove")
        self.assertIn("Removed tracks", [a["status"] for a in inventory(self.lib)["assets"]])
        with self.assertRaises(ValueError):
            cleanup(self.lib, self.preview)

    def test_purge_keeps_shared_audio_and_unrelated_orphans(self):
        other = self.lib.create("Other")
        self.lib.add(other, [self.source])
        orphan, _ = self.orphan()
        edit_tracks(self.lib, self.key, [self.track], "edit", "Color", "#112233")
        edit_tracks(self.lib, self.key, [self.track], "remove")
        self.lib.set_deleted(self.key, True)
        preview, _ = trash_plan(self.lib, self.key)
        self.assertEqual(preview["size"], 0)
        purge_trash(self.lib, self.key, preview)
        self.assertFalse(self.lib.trash())
        self.assertTrue(self.path.exists() and orphan.exists())
        self.assertEqual(self.lib.tracks(other)[0]["digest"], self.digest)
        self.assertFalse(list(self.lib.db.execute("PRAGMA foreign_key_check")))

    def test_empty_trash_counts_once_and_rechecks_preview(self):
        other = self.lib.create("Other")
        self.lib.add(other, [self.source])
        self.lib.set_deleted(self.key, True)
        preview, _ = trash_plan(self.lib, None)
        self.lib.set_deleted(other, True)
        with self.assertRaises(ValueError):
            purge_trash(self.lib, None, preview)
        self.assertEqual(len(self.lib.trash()), 2)
        preview, _ = trash_plan(self.lib, None)
        self.assertEqual(preview["size"], self.size)
        self.assertEqual(purge_trash(self.lib, None, preview), dict(removed=self.size, failed=0))
        self.assertFalse(self.path.exists())
        self.assertTrue(self.source.exists())
        self.assertFalse(self.lib.trash())

    def test_restored_project_cannot_be_purged(self):
        self.lib.set_deleted(self.key, True)
        preview, _ = trash_plan(self.lib, self.key)
        self.lib.set_deleted(self.key, False)
        with self.assertRaises(ValueError):
            purge_trash(self.lib, self.key, preview)
        self.assertTrue(self.path.exists())
        self.assertEqual(len(self.lib.tracks(self.key)), 1)

    def orphan(self):
        with wave.open(str(self.source), "wb") as stream:
            stream.setparams((1, 2, 44100, 0, "NONE", ""))
            stream.writeframes(bytes(2048))
        digest = self.lib._publish(self.source)[0]
        path = self.lib.path(digest)
        return path, {digest: identity(path)}

    def test_preview_revalidated_when_imported(self):
        path, preview = self.orphan()
        with self.assertRaises(ValueError):
            cleanup(self.lib, {"../source.wav": self.size})
        self.lib.add(self.key, [self.source])
        with self.assertRaises(ValueError):
            cleanup(self.lib, preview)
        self.assertTrue(path.exists())

    def test_cleanup_only_unreferenced_and_abandoned(self):
        edit_tracks(self.lib, self.key, [self.track], "remove")
        path, preview = self.orphan()
        temp = self.lib.staging / ("a"*32)
        temp.write_bytes(b"partial")
        other = self.lib.staging / "keep.txt"
        other.write_text("keep")
        with self.assertRaises(ValueError):
            cleanup(self.lib, preview)
        self.assertTrue(path.exists())
        preview[temp.name] = identity(temp)
        expected = path.stat().st_size + temp.stat().st_size
        self.assertEqual(cleanup(self.lib, preview), dict(removed=expected, failed=0))
        self.assertFalse(path.exists() or temp.exists())
        self.assertTrue(other.exists() and self.source.exists() and self.path.exists())
        self.assertFalse(list(self.lib.db.execute("PRAGMA foreign_key_check")))

    def test_changed_content_and_unmanaged_files_skipped(self):
        path, preview = self.orphan()
        other = path.with_name("notes.txt")
        other.write_text("keep")
        path.write_bytes(bytes(self.size))
        with self.assertRaises(ValueError):
            cleanup(self.lib, preview)
        self.assertEqual(cleanup(self.lib, {path.name: identity(path)}), dict(removed=0, failed=1))
        self.assertTrue(path.exists())
        self.assertTrue(other.exists())
