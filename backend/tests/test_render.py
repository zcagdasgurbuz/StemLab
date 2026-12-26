from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mixer import RATE, Track
from render import export, filename
from projects import Library
from track_edits import edit_tracks


class ExportTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.track = Track("Input", np.zeros((RATE, 2), dtype="float32"), [])
        self.controls = dict(gain=0, pan=0, mute=True, solo=False)

    def test_reliability_no_silent_omission(self):
        missing = Track("Bass", self.track.samples[:0], [])
        live = dict(self.controls, mute=False)
        tracks = [self.track, missing]
        with self.assertRaisesRegex(ValueError, "Bass"):
            export(self.root, tracks, [live, live], "mix", "FLOAT", True, "mix")
        self.assertFalse(list(self.root.iterdir()))
        for settings in ([live, self.controls], [dict(live, solo=True), live]):
            self.assertTrue(export(self.root, tracks, settings, "mix", "FLOAT", True, "mix"))

    def test_master_only_affects_full_mix(self):
        self.track.samples[:] = .5
        for mode in ("mix", "individual", "combined"):
            path, = export(self.root, [self.track], [dict(self.controls, mute=False)],
                           mode, "FLOAT", True, mode, master_db=-6)
            data, _ = sf.read(path)
            np.testing.assert_allclose(data, .5 * (10**(-6/20) if mode == "mix" else 1))

    def test_mp3_bitrates_and_decoding(self):
        for kbps, index in [(128, 9), (192, 11), (256, 13), (320, 14)]:
            path, = export(self.root, [self.track], [self.controls], "individual",
                           str(kbps), True, "", "MP3")
            header = Path(path).read_bytes()[:4]
            self.assertEqual(header[0], 255)
            self.assertEqual(header[2] >> 4, index)
            audio, rate = sf.read(path)
            self.assertEqual((audio.shape, rate), ((RATE, 2), RATE))

    def test_lossless_formats_and_safe_names(self):
        self.assertEqual(filename("../NUL"), "_NUL")
        self.track.samples[0] = [.125, -.25]
        for fmt, subtype in [("FLAC", "PCM_16"), ("FLAC", "PCM_24"), ("WAV", "FLOAT"),
                             ("WAV", "PCM_16"), ("WAV", "PCM_24")]:
            files = export(self.root, [self.track]*2, [self.controls]*2,
                           "individual", subtype, False, "", fmt)
            self.assertNotEqual(files[0], files[1])
            for path in files:
                self.assertEqual(sf.info(path).subtype, subtype)
                np.testing.assert_array_equal(sf.read(path)[0], self.track.samples)
        self.assertEqual(len(list(self.root.iterdir())), 10)

    def test_mix_respects_solo_and_selection_ignores_mutes(self):
        self.track.samples[0] = [.25, .25]
        settings = [dict(self.controls, mute=False, solo=True, pan=1),
                    dict(self.controls, mute=False), self.controls]
        for mode, levels, expected in [("mix", False, [0, .25]),
                                       ("combined", True, [.5, .75]),
                                       ("combined", False, [.75, .75])]:
            path, = export(self.root, [self.track]*3, settings, mode, "FLOAT", levels, mode)
            np.testing.assert_array_equal(sf.read(path)[0][0], expected)

    def test_prevention_scans_entire_sum_and_keeps_stereo_balance(self):
        samples = np.zeros((70000, 2), dtype="float32")
        samples[0], samples[-1] = [.25, -.125], [.5, -.75]
        track = Track("Long", samples, [])
        controls = dict(self.controls, mute=False)
        for mode in ("combined", "mix"):
            path, = export(self.root, [track]*2, [controls]*2, mode, "PCM_24", True, mode)
            np.testing.assert_allclose(sf.read(path)[0], samples * (10**(-.1/20)/.75), atol=2e-7)
        path, = export(self.root, [track]*2, [controls]*2, "mix", "FLOAT", True, "Full")
        np.testing.assert_array_equal(sf.read(path)[0], 2*samples)

    def test_individual_protection_and_normalization(self):
        loud = Track("Loud", np.array([[1.5, -.75]], dtype="float32"), [])
        quiet = Track("Quiet", np.array([[.25, -.125]], dtype="float32"), [])
        for mode, target in [("prevent", -1), ("normalize", -6)]:
            paths = export(self.root, [loud, quiet, self.track], [self.controls]*3,
                           "individual", "PCM_16", False, "", "FLAC", mode, target)
            peak = 10**((-.1 if mode == "prevent" else target)/20)
            np.testing.assert_allclose(sf.read(paths[0])[0][0], [peak, -peak/2], atol=4e-5)
            level = .25 if mode == "prevent" else peak
            np.testing.assert_allclose(sf.read(paths[1])[0][0], [level, -level/2], atol=4e-5)
            self.assertFalse(sf.read(paths[2])[0].any())
        np.testing.assert_array_equal(loud.samples, [[1.5, -.75]])

    def test_invalid_options_and_audio_leave_no_partial_files(self):
        for mode, target in [("preserve", -1), ("normalize", 1), ("normalize", float("nan")), ("bad", 0)]:
            with self.assertRaises(ValueError):
                export(self.root, [self.track], [self.controls], "individual", "PCM_24", True, "",
                       "WAV", mode, target)
        bad = Track("Bad", np.array([[np.inf, 0]], dtype="float32"), [])
        with self.assertRaisesRegex(ValueError, "Invalid audio"):
            export(self.root, [self.track, bad], [self.controls]*2, "individual", "PCM_24", True, "")
        self.assertFalse(list(self.root.iterdir()))

    def test_edit_copy_merge_remove_and_reopen(self):
        audio = self.root / "audio.wav"
        sf.write(audio, self.track.samples, RATE)
        lib = Library(self.root / "lib")
        self.addCleanup(lib.close)
        key = lib.create("Test")
        lib.add(key, [audio])
        source = lib.tracks(key)[0]["id"]
        edit_tracks(lib, key, [source], "edit", "A", "#123456")
        copy = edit_tracks(lib, key, [source], "duplicate")
        self.assertEqual(len(list((lib.folder(key)/"audio").iterdir())), 1)
        merged = edit_tracks(lib, key, [source, copy], "merge", "Pair", audio=audio)
        self.assertEqual([r["group_id"] for r in lib.tracks(key)], [None]*3)
        self.assertEqual(lib.tracks(key)[-1]["inputs"], [source, copy])
        edit_tracks(lib, key, [copy], "remove")
        lib.reorder(key, [merged, source])
        lib.close()
        lib = Library(self.root / "lib")
        self.addCleanup(lib.close)
        self.assertEqual([(r["name"], r["color"]) for r in lib.tracks(key)],
                         [("Pair", None), ("A", "#123456")])
