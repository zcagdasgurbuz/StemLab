from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with patch.object(sys, "argv", [__file__]):
    import desktop


class SplitCleanupTests(unittest.TestCase):
    def test_section_split_preserves_timeline_and_undo(self):
        import numpy as np
        import soundfile as sf
        from contextlib import closing

        with tempfile.TemporaryDirectory() as tmp, closing(desktop.Library(Path(tmp) / "lib")) as lib:
            source = Path(tmp) / "source.wav"
            samples = np.random.default_rng(1).uniform(-.5, .5, (150000, 2)).astype("float32")
            sf.write(source, samples, desktop.RATE, subtype="FLOAT")
            key = lib.make("Test", files=[source])
            api = desktop.Bridge(lib)
            tid = api.project("open", key)["tracks"][0]["id"]
            api._models = Mock()
            api._models.status.return_value = {"status": "Complete"}

            def split(path, folder, names, params):
                clip, rate = sf.read(path, dtype="float32")
                np.testing.assert_array_equal(clip, samples[start:end])
                for i in range(2):
                    sf.write(Path(folder) / f"{i}.wav", clip / 2, rate, subtype="FLOAT")
                return dict(stems=names)

            api._models.submit.side_effect = split
            for invalid in ([-1, 1], [5, 5], [20, 10], [1, 150001], [0, True]):
                with self.assertRaises(ValueError):
                    api.split_start(tid, ["a", "b"], {}, invalid)
            api._models.submit.assert_not_called()
            for start, end in [(0, 70000), (65500, 131100), (81000, 150000)]:
                api.split_start(tid, ["a", "b"], {}, [start, end])
                result = api.split_finish()
                self.assertEqual([t["name"] for t in result["tracks"]], ["A", "B", "Untouched"])
                self.assertEqual([s["mute"] for s in result["settings"]], [True, False, False, False])
                original, a, b, rest = [t.samples for t in api._mixer.tracks]
                np.testing.assert_array_equal(original, samples)
                np.testing.assert_allclose(a+b+rest, samples, atol=1e-7)
                self.assertFalse(a[:start].any() or a[end:].any())
                self.assertFalse(rest[start+300:end-300].any())
                api.history_step(key, "undo")
                self.assertEqual(len(lib.tracks(key)), 1)
            api.history_step(key, "redo")
            self.assertEqual(len(lib.tracks(key)), 4)

    def test_unrelated_error_is_reported(self):
        tmp = Mock()
        tmp.cleanup.side_effect = PermissionError("access denied")
        with self.assertRaises(PermissionError):
            desktop._release_split_folder(tmp)

    @unittest.skipUnless(sys.platform == "win32", "Windows directory sharing")
    def test_cancel_while_folder_is_still_open(self):
        bridge = desktop.Bridge.__new__(desktop.Bridge)
        bridge._commands = threading.Lock()
        bridge._models = Mock()
        with tempfile.TemporaryDirectory() as root:
            tmp = tempfile.TemporaryDirectory(dir=root)
            bridge._job = ("source", tmp, {})
            folder = Path(tmp.name)
            (folder / "0.wav").touch()
            with subprocess.Popen(
                [sys.executable, "-c", "import sys; print('ready', flush=True); sys.stdin.read()"],
                cwd=folder, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                creationflags=subprocess.CREATE_NO_WINDOW,
            ) as holder:
                self.assertEqual(holder.stdout.readline().strip(), b"ready")
                try:
                    bridge.split_cancel()
                    bridge._models.stop.assert_called_once()
                    self.assertIsNone(bridge._job)
                    self.assertTrue(folder.exists())
                    next_job = bridge._job = ("next", Mock(), {})
                finally:
                    holder.stdin.close()
            for _ in range(60):
                if not folder.exists():
                    break
                threading.Event().wait(0.05)
            self.assertFalse(folder.exists())
            self.assertIs(bridge._job, next_job)
