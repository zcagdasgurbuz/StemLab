from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import output

# pywebview resolves argv[0] to a directory, even under a zipped unittest runner.
with patch.object(sys, "argv", [__file__]):
    import desktop


class OutputTests(unittest.TestCase):
    def setUp(self):
        audio = patch.object(output, "sd")
        self.sd = audio.start()
        self.addCleanup(audio.stop)
        self.sd.PortAudioError = RuntimeError
        self.sd.query_hostapis.return_value = [
            dict(name="MME", devices=[0], default_output_device=0),
            dict(name="Windows WASAPI", devices=[1, 2, 3], default_output_device=2)]
        self.sd.query_devices.return_value = [
            dict(name="USB", max_output_channels=2),
            dict(name="Mic", max_output_channels=0),
            dict(name="USB", max_output_channels=2),
            dict(name="Monitor", max_output_channels=2)]

    def test_stereo_only_and_index_changes(self):
        self.assertEqual(output.output_choices(), dict(names=["Monitor", "USB"], default="USB"))
        output.start_output(None)
        self.assertEqual(self.sd.OutputStream.call_args.kwargs["device"], 2)
        devices = self.sd.query_devices.return_value
        devices[2], devices[3] = devices[3], devices[2]
        output.start_output(None, 512, "USB")
        options = self.sd.OutputStream.call_args.kwargs
        self.assertEqual((options["device"], options["blocksize"]), (3, 512))

    def test_explicit_output_never_falls_back(self):
        with self.assertRaises(ValueError):
            output.start_output(None, name="Unplugged")
        self.sd.OutputStream.assert_not_called()
        self.sd.OutputStream.side_effect = RuntimeError("busy")
        with self.assertRaises(ValueError):
            output.start_output(None, name="Monitor")
        self.sd.OutputStream.assert_called_once()

    def test_export_folder_is_shared_and_stable(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(desktop, "ModelManager"):
            root = Path(folder).resolve()
            lib = desktop.Library(root / "lib")
            try:
                api = desktop.Bridge(lib)
                default = api._export_settings()
                custom = root / "My exports"
                custom.mkdir()
                api._window = Mock()
                api._window.create_file_dialog.return_value = (str(custom),)
                saved = api.set_export_folder()
                self.assertEqual(saved, dict(exportHome=str(custom), customExport=True))
                api = desktop.Bridge(lib)
                api._window = Mock()
                dialog = api._window.create_file_dialog
                dialog.return_value = None
                self.assertIsNone(api.set_export_folder())
                self.assertEqual(api._lists()["exportHome"], str(custom))
                api.export_tab({})
                api.project_folder("project")
                dialog.side_effect = [str(root), None, None]
                with patch.object(api, "_selection", return_value=([], {})), patch.object(desktop, "export") as write:
                    for _ in range(2):
                        api.export_audio("project", [], "mix", "wav", "FLOAT", False, "Mix")
                    self.assertEqual(write.call_args.args[0], root)
                    write.assert_called_once()
                self.assertEqual([c.kwargs["directory"] for c in dialog.call_args_list], [str(custom)] * 5)
                api.project_folder()
                self.assertNotIn("directory", dialog.call_args.kwargs)
                custom.rmdir()
                self.assertEqual(api._export_settings(), default)
                custom.mkdir()
                self.assertEqual(api.set_export_folder(True), default)
                self.assertEqual(desktop.Bridge(lib)._export_settings(), default)
            finally:
                lib.close()

    def test_project_subfolder_for_audio_exports(self):
        import numpy as np
        from contextlib import closing
        with tempfile.TemporaryDirectory() as folder, patch.object(desktop, "ModelManager"), closing(
                desktop.Library(Path(folder) / "lib")) as lib:
            root = Path(folder)
            key = lib.create("Live session")
            api = desktop.Bridge(lib)
            api._window = Mock()
            dialog = api._window.create_file_dialog
            dialog.side_effect = [None, [folder], [folder], [folder]]
            track = desktop.Track("Guitar", np.zeros((1024, 2), dtype="float32"), [])
            api._selection = Mock(return_value=([track], [dict(gain=0, pan=0, mute=False, solo=False)]))
            args = (key, [], "individual", "WAV", "FLOAT", True, "")
            target = root / "Live session"
            self.assertIsNone(api.export_audio(*args, project_subfolder=True))
            self.assertFalse(target.exists())
            for filename in ("Guitar.wav", "Guitar (2).wav"):
                result = api.export_audio(*args, project_subfolder=True)
                self.assertEqual(Path(result[0]), target / filename)
            self.assertTrue((target / "Guitar.wav").is_file())
            self.assertEqual(Path(api.export_audio(*args)[0]), root / "Guitar.wav")

    def test_project_folder_preference(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(desktop, "ModelManager"):
            root = Path(folder) / "lib"
            custom = Path(folder).resolve() / "My projects"
            custom.mkdir()
            lib = desktop.Library(root)
            try:
                api = desktop.Bridge(lib)
                api._window = Mock()
                original = lib.folder(lib.create("Old"))
                api._window.create_file_dialog.side_effect = [[str(original)], [str(custom)], None]
                with self.assertRaises(ValueError):
                    api.set_project_folder()
                self.assertTrue(api.set_project_folder()["customHome"])
                self.assertIsNone(api.set_project_folder())
                api.set_idle(15)
            finally:
                lib.close()
            lib = desktop.Library(root)
            try:
                self.assertEqual(lib.home, custom)
                created = lib.folder(lib.create("New"))
                self.assertEqual(created.parent, custom)
                api = desktop.Bridge(lib)
                self.assertFalse(api.set_project_folder(True)["customHome"])
                self.assertEqual(lib.home, root / "Projects")
                self.assertTrue(original.is_dir() and created.is_dir())
            finally:
                lib.close()

    def test_pause_end_and_replay_release_device(self):
        import numpy as np
        with tempfile.TemporaryDirectory() as folder, patch.object(desktop, "ModelManager"):
            api = desktop.Bridge(Mock(root=Path(folder)))
            api._mixer.load([desktop.Track("test", np.ones((1024, 2), dtype="float32"), [])],
                            [dict(gain=0, pan=0, mute=False, solo=False)])
            block = np.zeros((512, 2), dtype="float32")
            with patch.object(desktop, "start_output") as start:
                first, second = Mock(latency=.05), Mock(latency=.05)
                start.side_effect = [first, second]
                api.transport(True, 0)
                callback = start.call_args.args[0]
                callback(block, 512)
                self.assertTrue(api.status()["playing"])
                first.close.assert_not_called()
                with patch.object(api._silent, "wait", side_effect=lambda _: callback(block, 512)):
                    paused = api.transport(False, None)
                self.assertEqual(paused["frame"], 512)
                self.assertEqual(block[-1, 0], 0)
                first.stop.assert_called_once()
                first.close.assert_called_once()
                api.transport(True, None)
                callback(block, 512)
                self.assertFalse(api.status()["playing"])
                self.assertIsNone(api.status()["latency"])
                second.stop.assert_called_once()
                second.close.assert_called_once()
                self.assertEqual(start.call_count, 2)

    def test_preferences_and_pause_guard(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(desktop, "ModelManager"):
            lib = desktop.Library(Path(folder)/"lib")
            try:
                api = desktop.Bridge(lib)
                api.set_sidebar(True)
                api.set_buffer(2048)
                stream = api._stream = Mock()
                with self.assertRaises(ValueError):
                    api.set_output("Missing")
                stream.close.assert_not_called()
                api.set_output("Monitor")
                stream.close.assert_called_once()
                self.assertIsNone(api._stream)
                api.set_idle(15)
                again = desktop.Bridge(lib)
                self.assertEqual(again.audio_outputs()["selected"], "Monitor")
                self.assertTrue(again._compact)
                self.assertEqual((again._frames, again._minutes), (2048, 15))
                again._mixer = Mock(playing=True)
                with self.assertRaises(ValueError):
                    again.set_output("")
                again._mixer.playing = False
                again.set_output("")
                self.assertEqual(again.audio_outputs()["selected"], "")
            finally:
                lib.close()
