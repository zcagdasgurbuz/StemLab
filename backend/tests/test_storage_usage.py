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
    def test_independent_project_copy_survives_purge(self):
        import analysis
        import json
        lib = self.lib
        analysis.init(lib.db)
        lib.save_pitch(self.key, {self.track: self.source}, 1)
        child = lib.tracks(self.key)[1]["id"]
        lib.set_instrument(child, "electric_bass")
        edit_tracks(lib, self.key, [child], "edit", "Bass", "#abcd12")
        with lib.db:
            lib.write_master(self.key, -4)
            config = json.dumps(dict(version=analysis.VERSION, tasks=["tempo"]))
            lib.db.execute("INSERT INTO analysis_cache VALUES (?,?,?)", (self.digest, config, '{"bpm":120}'))
            lib.db.execute("INSERT INTO track_analysis VALUES (?,?,?,?,?)",
                           (child, config, '{"bpm":118}', 1, "project"))
        copy = lib.duplicate_project(self.key, "Copy")
        first, second = lib.tracks(copy)
        self.assertEqual(second["group_id"], first["id"])
        self.assertTrue(first["is_source"])
        self.assertEqual((second["color"], second["instrument"]), ("#abcd12", "electric_bass"))
        self.assertEqual(lib.master_gain(copy), -4)
        path = lib.path(second["digest"])
        self.assertFalse(path.samefile(self.path))
        self.assertEqual(path.read_bytes(), self.path.read_bytes())
        self.assertEqual(inventory(lib)["audio"], 2*self.size)
        self.assertTrue(all(p["shared"] == 0 for p in inventory(lib)["projects"]))
        lib.add(copy, [self.source])
        self.assertTrue(all(r["digest"] == second["digest"] for r in lib.tracks(copy)))
        lib.set_deleted(self.key, True)
        plan, _ = trash_plan(lib, self.key)
        self.assertEqual(purge_trash(lib, self.key, plan)["removed"], self.size)
        self.assertFalse(self.path.exists())
        root = lib.root
        lib.close()
        lib = Library(root)
        self.addCleanup(lib.close)
        self.assertEqual(path.read_bytes(), self.source.read_bytes())
        entry = analysis.view(lib.db, copy)[second["id"]]
        self.assertEqual(entry["overrides"]["bpm"], 118)
        self.assertTrue(entry["reference"])
        self.assertTrue(lib.tracks(copy)[0]["is_source"])
        lib.set_deleted(copy, True)
        plan, _ = trash_plan(lib, copy)
        self.assertEqual(purge_trash(lib, copy, plan)["removed"], self.size)
        self.assertFalse(path.exists())

    def test_duplicate_rejects_conflicts_and_corrupt_audio(self):
        with self.assertRaises(ValueError):
            self.lib.duplicate_project(self.key, "FIRST")
        self.path.write_bytes(self.source.read_bytes() + b"changed")
        with self.assertRaises(ValueError):
            self.lib.duplicate_project(self.key, "Copy")
        self.assertEqual(len(self.lib.projects()), 1)
        self.assertEqual(len(inventory(self.lib)["assets"]), 1)

    def test_open_invalid_folder_keeps_library_intact(self):
        from project_folders import open_folder
        folder = self.source.parent / "Empty"
        folder.mkdir()
        with self.assertRaises(ValueError):
            open_folder(self.lib, folder)
        (folder / "StemLab.json").write_text("not a project")
        with self.assertRaises(ValueError):
            open_folder(self.lib, folder)
        self.assertEqual(len(self.lib.projects()), 1)

    def test_folder_roundtrip(self):
        import analysis
        from project_folders import open_folder, export_folder
        import shutil
        lib = self.lib
        analysis.init(lib.db)
        folder = self.source.parent / "Stems"
        folder.mkdir()
        for name in ("Drums.WAV", "Bass.wav"):
            shutil.copyfile(self.source, folder / name)
        (folder / "ignored.txt").write_text("notes")
        key = open_folder(lib, folder)
        rows = lib.tracks(key)
        self.assertEqual([r["name"] for r in rows], ["Bass", "Drums"])
        self.assertNotEqual(rows[0]["digest"], self.digest)
        ids = [r["id"] for r in rows]
        lib.reorder(key, ids, ids[1], ids[0])
        with lib.db:
            lib.write_master(key, -6)
            config = '{"version":1,"tasks":["tempo"]}'
            lib.db.execute("INSERT INTO analysis_cache VALUES (?,?,?)", (rows[0]["digest"], config, '{"bpm":120}'))
            lib.db.execute("INSERT INTO track_analysis VALUES (?,?,?,?,?)", (ids[0], config, '{}', 1, "project"))
        saved = export_folder(lib, key, folder)
        self.assertNotEqual(saved, export_folder(lib, key, folder))
        new = open_folder(lib, saved)
        copied = lib.tracks(new)
        self.assertEqual(lib.master_gain(new), -6)
        self.assertEqual(copied[1]["group_id"], copied[0]["id"])
        self.assertNotEqual(copied[0]["digest"], rows[0]["digest"])
        self.assertTrue(analysis.view(lib.db, new)[copied[0]["id"]]["reference"])
        next((saved / "Audio").iterdir()).write_bytes(self.source.read_bytes()+b"corrupt")
        with self.assertRaises(ValueError):
            open_folder(lib, saved)
        self.assertEqual(len(lib.projects()), 3)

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
