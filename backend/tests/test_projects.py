import sys
import tempfile
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import migration
import projects
import storage


class FolderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.lib = projects.Library(self.root)
        self.addCleanup(self.lib.close)
        self.audio = self.root / "input.wav"
        with wave.open(str(self.audio), "wb") as stream:
            stream.setparams((1, 2, 44100, 0, "NONE", ""))
            stream.writeframes(bytes(1024))

    def test_mp4_audio_import(self):
        import av
        import numpy as np
        import soundfile as sf

        inputs = self.root / "Media"
        inputs.mkdir()
        video = inputs / "Take.MP4"
        silent = self.root / "Silent.mp4"
        for path in (video, silent):
            with av.open(str(path), "w", format="mp4") as output:
                picture = output.add_stream("mpeg4", rate=25)
                picture.cctx.width = picture.cctx.height = 32
                if path == video:
                    audio = output.add_stream("aac", rate=48000)
                    audio.cctx.layout = "stereo"
                frame = av.VideoFrame.from_ndarray(np.zeros((32, 32, 3), dtype="uint8"), format="rgb24")
                output.mux(picture.encode(frame))
                output.mux(picture.encode(None))
                if path == video:
                    samples = np.zeros((2, 48000), dtype="float32")
                    samples[0] = 0.25 * np.sin(2 * np.pi * 440 * np.arange(48000) / 48000)
                    frame = av.AudioFrame.from_ndarray(samples, format="fltp", layout="stereo")
                    frame.sample_rate = 48000
                    output.mux(audio.encode(frame))
                    output.mux(audio.encode(None))
        original = video.read_bytes()
        key = self.lib.open_folder(inputs)
        row, = self.lib.tracks(key)
        self.assertEqual(row["name"], "Take")
        path = self.lib.folder(key) / "audio" / row["digest"]
        self.assertEqual(sf.info(path).format, "WAV")
        samples, rate = sf.read(path)
        self.assertEqual(rate, 44100)
        self.assertAlmostEqual(len(samples), rate, delta=1024)
        self.assertGreater(np.std(samples[:, 0]), 0.1)
        self.assertLess(np.std(samples[:, 1]), 0.01)
        self.assertEqual(video.read_bytes(), original)
        self.lib.add(key, [video])
        self.assertEqual(self.lib.tracks(key)[1]["digest"], row["digest"])
        with self.assertRaisesRegex(ValueError, "no audio track"):
            self.lib.add(key, [silent])
        self.assertEqual(len(self.lib.tracks(key)), 2)

    def test_height_follows_track_and_resets_independently(self):
        lib = self.lib
        key = lib.make("Layout", files=[self.audio, self.audio])
        a, b = [t["id"] for t in lib.tracks(key)]
        lib.set_track_height(key, a, 210)
        lib.set_track_height(key, b, 155)
        lib.reorder(key, [b, a])
        self.assertEqual([t.get("height") for t in lib.tracks(key)], [155, 210])
        lib.set_track_height(key, b, None)
        self.assertEqual([t.get("height") for t in lib.tracks(key)], [None, 210])
        for invalid in (True, 73, 481, 95.5):
            with self.assertRaises(ValueError):
                lib.set_track_height(key, a, invalid)

    def test_move_reopen_and_duplicate(self):
        lib = self.lib
        key = lib.make("First", files=[self.audio])
        moved = lib.folder(key).rename(self.root / "Moved.stemlab")
        key = lib.open_folder(moved)
        self.assertEqual(len(lib.projects()), 1)
        self.assertTrue(lib.folder(key).samefile(moved))
        lib.activate(key)
        with lib.access(key, True) as doc:
            doc["master"] = -4
        copy = lib.duplicate_project(key, "Second")
        digest = lib.tracks(key)[0]["digest"]
        self.assertFalse(lib.path(digest, copy).samefile(lib.path(digest, key)))
        lib.activate(copy)
        self.assertEqual(lib.master_gain(copy), -4)
        with lib.access(copy, True) as doc:
            doc["master"] = -1
        lib.activate(key)
        self.assertEqual(lib.master_gain(key), -4)

    def test_reliability_preserve_damaged_manifest(self):
        key = self.lib.make("Recover", files=[self.audio])
        folder = self.lib.folder(key)
        with self.lib.access(key, True) as doc:
            doc["master"] = -6
        path = folder / "project.json"
        path.write_bytes(b'{"version":2,')
        self.lib.activate(key)
        self.assertEqual(len(self.lib.tracks(key)), 1)
        self.assertEqual([p.read_bytes() for p in folder.glob("project-*.broken")], [b'{"version":2,'])
        self.assertTrue(self.lib.warnings)

    def test_reliability_do_not_replace_unknown_version(self):
        key = self.lib.make("Future", files=[self.audio])
        folder = self.lib.folder(key)
        with self.lib.access(key, True) as doc:
            doc["master"] = -3
        path = folder / "project.json"
        data = b'{"version":3}'
        path.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "different version"):
            self.lib.activate(key)
        self.assertEqual(path.read_bytes(), data)

    def test_reliability_mismatched_backup_keeps_both_files(self):
        key = self.lib.make("First", files=[self.audio])
        other = self.lib.make("Second", files=[self.audio])
        folder = self.lib.folder(key)
        path = folder / "project.json"
        damaged = path.read_bytes().replace(b'"master": 0', b'"master": 900')
        path.write_bytes(damaged)
        backup = (self.lib.folder(other) / "project.json").read_bytes()
        previous = folder / "project.previous.json"
        previous.write_bytes(backup)
        with self.assertRaisesRegex(ValueError, "different project"):
            self.lib.activate(key)
        self.assertEqual(path.read_bytes(), damaged)
        self.assertEqual(previous.read_bytes(), backup)

    def test_reliability_invalid_report_does_not_block_tracks(self):
        key = self.lib.make("Broken notes", files=[self.audio])
        with self.lib.access(key, True) as doc:
            doc["tracks"][0]["analysis"] = {"result": "bad"}
        self.assertEqual(list(self.lib.analysis_rows(key)), [])
        self.assertTrue(self.lib.warnings)

    def test_restore_previous_after_damage(self):
        lib = self.lib
        key = lib.make("First", files=[self.audio])
        with lib.access(key, True) as doc:
            doc["master"] = -6
        (lib.folder(key) / "project.json").write_bytes(b"{")
        lib.activate(key)
        self.assertEqual(lib.master_gain(key), 0)
        self.assertEqual(len(lib.tracks(key)), 1)

    def test_lock_and_conflicting_save(self):
        key = self.lib.create("First")
        self.lib.activate(key)
        other = projects.Library(self.root / "other")
        self.addCleanup(other.close)
        folder = self.lib.folder(key)
        with self.assertRaises(RuntimeError):
            other.open_folder(folder)
        path = folder / "project.json"
        changed = path.read_bytes() + b" "
        path.write_bytes(changed)
        with self.assertRaisesRegex(ValueError, "changed on disk"):
            with self.lib.access(key, True) as doc:
                doc["master"] = -2
        self.assertEqual(path.read_bytes(), changed)

    def test_migration_preserves_source_and_resumes(self):
        source = self.root / "legacy"
        old = storage.Library(source)
        try:
            key = old.create("Legacy")
            old.add(key, [self.audio])
            old.set_recent(key, False)
            old.set_deleted(old.create("Archived"), True)
        finally:
            old.close()
        db = source / "stemlab.db"
        before = db.read_bytes()
        migration.migrate(self.lib, source)
        self.assertFalse(self.lib.warnings)
        (self.root / "migration-v2.json").unlink()
        migration.migrate(self.lib, source)
        self.assertEqual(db.read_bytes(), before)
        self.assertEqual(len(self.lib.trash()), 1)
        item, = self.lib.projects()
        self.assertTrue(item["hiddenRecent"])
        self.lib.activate(item["id"])
        row, = self.lib.tracks(item["id"])
        self.assertEqual(self.lib.path(row["digest"]).read_bytes(), self.audio.read_bytes())
