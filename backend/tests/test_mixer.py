import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mixer import Mixer, Track


def level(**kwargs):
    return dict(dict(mute=False, solo=False, gain=0, pan=0), **kwargs)


class MixerTest(unittest.TestCase):
    def test_detail_envelope_uses_only_visible_frames(self):
        samples = np.array([[1, 1], [0, -.4], [.2, 0], [-.8, 0], [0, 1]])
        self.assertEqual(Track.envelope(samples[1:4], 2), [.4, .8])
        self.assertEqual(Track.envelope(samples[1:4]), [.4, .2, .8])

    def setUp(self):
        self.m = Mixer(fade_frames=0)  # Test the underlying unmodified sum.
        self.x = np.arange(20, dtype="float32").reshape(10, 2) / 100
        self.y = self.x[:5] * 2
        self.m.load([Track("x", self.x, []), Track("y", self.y, [])],
                    [level(), level()])
        self.m.transport(True)

    def test_preview_ignores_mute_and_solo_but_keeps_gain_cursor_and_bounds(self):
        self.m.mix([level(mute=True, pan=-1), level(solo=True)])
        self.m.transport(False, 7)
        self.m.preview_section(0, 2, 6)
        np.testing.assert_allclose(self.block(3), self.x[2:5] * [1, 0])
        self.assertEqual(self.m.status()["previewFrame"], 5)
        tail = self.block(4)
        np.testing.assert_allclose(tail[0], self.x[5] * [1, 0])
        self.assertFalse(tail[1:].any())
        self.assertFalse(self.m.playing)
        self.assertEqual(self.m.frame, 7)
        self.assertTrue(self.m.settings[0]["mute"])
        self.m.preview_section(1, 0, 4)
        self.m.transport(False)
        self.assertFalse(self.block(2).any())
        self.assertIsNone(self.m.status()["previewFrame"])
        with self.assertRaises(ValueError):
            self.m.preview_section(1, 2, 6)

    def block(self, count):
        out = np.empty((count, 2), dtype="float32")
        self.m.render(out, count)
        return out

    def test_seek_and_short_track(self):
        for index in [3, 7, 1, 4]:
            self.m.transport(True, index)
            expected = self.x[index:index+3] + np.pad(self.y, ((0,5),(0,0)))[index:index+3]
            np.testing.assert_allclose(self.block(3), expected)

    def test_switch_without_rewind(self):
        self.m.mix([level(solo=True), level()])
        np.testing.assert_allclose(self.block(2), self.x[:2])
        self.m.mix([level(mute=True), level()])
        np.testing.assert_allclose(self.block(3), self.y[2:5])
        np.testing.assert_equal(self.block(1), 0)

    def test_gain_and_balance(self):
        self.m.mix([level(pan=1, gain=-6), level(mute=True)])
        out = self.block(5)
        np.testing.assert_equal(out[:,0], 0)
        np.testing.assert_allclose(out[:,1], self.x[:5,1]*10**(-6/20), rtol=1e-6)

    def test_pause_and_end(self):
        self.m.transport(False, 9)
        np.testing.assert_equal(self.block(3), 0)
        self.assertEqual(self.m.frame, 9)
        self.m.transport(True)
        out = self.block(3)
        np.testing.assert_equal(out[0], self.x[-1])
        np.testing.assert_equal(out[1:], 0)
        self.assertFalse(self.m.playing)
        self.m.transport(True)
        self.assertEqual(self.m.frame, 0)

    def test_count_in_holds_position_and_starts_mid_buffer(self):
        self.m.transport(True, 3, dict(bpm=120, meter="4/4", bars=1))
        self.assertEqual(self.m.status()["countIn"], 4)
        first = self.block(22050)
        self.assertEqual(self.m.frame, 3)
        self.assertEqual(self.m.status()["countIn"], 3)
        self.assertGreater(first.max(), .1)
        np.testing.assert_equal(first[:, 0], first[:, 1])
        rest = self.block(3 * 22050 - 4)
        self.assertGreater(first.max(), rest.max())
        self.assertEqual(self.m.frame, 3)
        block = self.block(8)
        np.testing.assert_equal(block[:4], 0)
        np.testing.assert_allclose(block[4:6], self.x[3:5] + self.y[3:5])
        np.testing.assert_allclose(block[6:], self.x[5:7])
        self.assertEqual(self.m.frame, 7)
        self.assertEqual(self.m.status()["countIn"], 0)

    def test_two_bar_fractional_tempo_and_seek(self):
        self.m.transport(True, 0, dict(bpm=127.7, meter="6/8", bars=2))
        self.assertEqual(self.m.status()["countIn"], 12)
        self.block(1024)
        self.m.transport(None, 6)
        self.block(round(44100 * 60 * 6 / 127.7) - 1024)
        self.assertEqual(self.m.frame, 6)
        np.testing.assert_equal(self.block(1)[0], self.x[6])

    def test_pause_stop_and_project_load_cancel_count_in(self):
        lead = dict(bpm=90, meter="3/4", bars=1)
        self.m.transport(True, 4, lead)
        self.block(512)
        self.m.transport(False)
        self.assertEqual(self.m.frame, 4)
        np.testing.assert_equal(self.block(512), 0)
        self.m.transport(True, 4, lead)
        self.m.transport(False, 0)
        self.assertEqual(self.m.status()["countIn"], 0)
        self.assertEqual(self.m.frame, 0)
        self.m.transport(True, 4, lead)
        self.m.load([], [])
        self.assertEqual(self.m.status()["countIn"], 0)
        np.testing.assert_equal(self.block(64), 0)

    def test_reject_invalid_count_in(self):
        for bad in [dict(bpm=0), dict(bars=50), dict(meter="4/0"), dict(bpm=float("nan"))]:
            lead = dict(bpm=120, meter="4/4", bars=1)
            self.assertRaises(ValueError, self.m.transport, True, 0, lead | bad)

    def test_master_before_clip_meter_and_count_in(self):
        self.x[:] = .8
        self.y[:] = .8
        self.m.mix(self.m.settings, -6)
        expected = 1.6 * 10**(-6/20)
        np.testing.assert_allclose(self.block(3), expected, rtol=1e-6)
        self.assertAlmostEqual(self.m.status()["peak"], expected, places=6)
        self.m.mix(self.m.settings, 6)
        np.testing.assert_equal(self.block(1), 1)
        self.assertGreater(self.m.status()["peak"], 1)
        self.m.mix(self.m.settings, -60)
        self.m.transport(True, 0, dict(bpm=120, meter="4/4", bars=1))
        np.testing.assert_equal(self.block(88204), 0)
        self.assertEqual(self.m.frame, 4)
        for invalid in (float("nan"), 7, -61):
            self.assertRaises(ValueError, self.m.mix, self.m.settings, invalid)

    def test_invalid_controls(self):
        with self.assertRaises(ValueError):
            self.m.mix([level(pan=float("nan")), level()])
        with self.assertRaises(ValueError):
            self.m.mix([])

    def test_long_block(self):
        self.m.load([Track("long", np.full((5000, 2), .75, "f"), [])], [level(gain=6)])
        self.m.transport(True)
        np.testing.assert_equal(self.block(5000), 1)
        self.assertGreater(self.m.status()["peak"], 1)


class LiveTransitionTest(unittest.TestCase):
    def setUp(self):
        self.m = Mixer()
        data = np.full((8192, 2), .5, dtype="float32")
        data[4096:] = -.5
        self.m.load([Track("a", data, []), Track("b", -data, [])],
                    [level(solo=True), level()])
        self.m.transport(True)
        self.start = self.block()

    def block(self):
        out = np.empty((512, 2), dtype="float32")
        self.m.render(out, len(out))
        return out[:, 0]

    def test_master_ramp_keeps_routing(self):
        routes = self.m.routes
        self.m.mix(self.m.settings, -60)
        y = self.block()
        self.assertIs(routes, self.m.routes)
        self.assertEqual(y[0], .5)
        self.assertLess(np.abs(np.diff(y)).max(), .005)
        np.testing.assert_equal(y[220:], 0)

    def test_live_switch(self):
        self.m.mix([level(), level(solo=True)])
        y = self.block()
        self.assertEqual(y[0], self.start[-1])
        self.assertLess(np.abs(np.diff(y)).max(), .005)
        np.testing.assert_equal(y[220:], -.5)
        self.assertEqual(self.m.frame, 1024)

    def test_seek_and_pause(self):
        self.m.transport(frame=4096)
        y = self.block()
        self.assertEqual(y[0], .5)
        self.assertEqual(y[-1], -.5)
        self.m.transport(False)
        y = self.block()
        self.assertEqual(y[0], -.5)
        np.testing.assert_equal(y[220:], 0)
        self.assertEqual(self.m.frame, 4608)
        np.testing.assert_equal(self.block(), 0)

    def test_identical_settings(self):
        self.assertEqual(self.start[0], 0)
        self.m.mix([level(solo=True), level()])
        np.testing.assert_equal(self.block(), .5)

    def test_mute_and_unmute(self):
        self.m.mix([level(mute=True), level(mute=True)])
        self.assertEqual(self.block()[-1], 0)
        self.m.mix([level(solo=True), level()])
        y = self.block()
        self.assertEqual(y[0], 0)
        self.assertEqual(y[-1], .5)


if __name__ == "__main__":
    unittest.main()
