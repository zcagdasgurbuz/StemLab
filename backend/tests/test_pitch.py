from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
import soundfile as sf

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from history import History, snapshot
from pitch import PitchJob, RATE, transpose, validate
from projects import Library


class PitchTests(unittest.TestCase):
    def test_stereo_pitch_and_duration(self):
        freqs = np.array([440., 660.])
        audio = (.3*np.sin(2*np.pi*np.arange(2*RATE)[:, None]*freqs/RATE)).astype('f')
        for steps in (1, -2):
            out = transpose(audio.copy(), steps)
            self.assertEqual(out.shape, audio.shape)
            spectrum = np.abs(np.fft.rfft(out*np.hanning(len(out))[:, None], n=RATE*4, axis=0))
            np.testing.assert_allclose(spectrum.argmax(axis=0)/4, freqs*2**(steps/12), atol=.65)

    def test_attacks(self):
        audio = np.zeros((3*RATE, 2), 'f')
        locations = [11025, 33075, 90000]
        audio[locations] = .8
        for bass in (False, True):
            out = transpose(audio, 1, bass)
            for i in locations:
                peak = np.argmax(abs(out[i-5000:i+5000, 0]))
                self.assertLessEqual(abs(peak-5000), 2)

    def test_limits(self):
        for invalid in (0, 13, -13, True, .5):
            with self.assertRaises(ValueError):
                validate(invalid)
        for n in (-12, 12):
            self.assertFalse(transpose(np.zeros((37, 2), 'f'), n).any())

    def test_batch(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        lib = Library(root/'library')
        self.addCleanup(lib.close)
        key = lib.create("Pitch test")
        files = [root/'Bass.wav', root/'Drums.wav', root/'Lead.wav']
        for i, path in enumerate(files):
            sf.write(path, .2*np.sin(np.arange(RATE+i)*.1), RATE)
        lib.add(key, files)
        a, b, c = [t['id'] for t in lib.tracks(key)]
        lib.activate(key)
        lib.set_instrument(a, "bass")
        with lib.access(key, True) as doc:
            doc["tracks"][0].update(gain_db=-3, pan=.2, solo=True)
            doc["tracks"][2]["mute"] = True
        before = snapshot(lib, key)
        args = lib, key, [a, c], [RATE, RATE+2], 1
        job = PitchJob()
        job.cancel.set()
        self.assertIsNone(job.run(*args))
        self.assertEqual(snapshot(lib, key), before)
        history = History()
        with history.record(lib, key, "pitch shift"):
            x, y = PitchJob().run(*args)
        rows = lib.tracks(key)
        self.assertEqual([t['id'] for t in rows], [a, x, b, c, y])
        self.assertEqual([t['group_id'] for t in rows], [None, a, None, None, c])
        self.assertEqual([t['mute'] for t in rows], [1, 0, 0, 1, 1])
        self.assertEqual([t['solo'] for t in rows], [0, 1, 0, 0, 0])
        self.assertEqual((rows[1]['gain_db'], rows[1]['pan'], rows[1]['instrument']), (-3, .2, 'bass'))
        after = snapshot(lib, key)
        history.step(lib, key, 'undo')
        self.assertEqual(snapshot(lib, key), before)
        history.step(lib, key, 'redo')
        self.assertEqual(snapshot(lib, key), after)

        # Shift a parent and its child together, leaving the other branch untouched.
        original = lib.tracks(key)
        with history.record(lib, key, "pitch shift"):
            parent, child = PitchJob().run(lib, key, [a, x], [RATE, RATE], -1, True)
        shifted = lib.tracks(key)
        self.assertEqual([r['id'] for r in shifted], [parent, child, b, c, y])
        self.assertEqual(shifted[1]['group_id'], parent)
        for old, new in zip(original, shifted):
            for field in ('name', 'gain_db', 'pan', 'mute', 'solo', 'instrument', 'color'):
                self.assertEqual(old[field], new[field])
            self.assertEqual(old['digest'] != new['digest'], old['id'] in [a, x])
        changed = snapshot(lib, key)
        history.step(lib, key, 'undo')
        self.assertEqual(snapshot(lib, key), after)
        history.step(lib, key, 'redo')
        self.assertEqual(snapshot(lib, key), changed)
