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
