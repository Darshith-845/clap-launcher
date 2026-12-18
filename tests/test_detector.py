"""Tests for the clap detector using synthetic audio.

Run with:  python3 -m unittest discover -s tests -v
(or `pytest` if you have it).
"""

import os
import sys
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from clap_launcher.config import DEFAULTS, _merge  # noqa: E402
from clap_launcher.detector import (  # noqa: E402
    ClapDetector,
    DetectorSettings,
    DoubleClapDetector,
    frame_features,
    suggest_settings,
)
from clap_launcher.launcher import build_commands  # noqa: E402

RATE = 16000


def silence(seconds, level=0.002, seed=0):
    """Quiet room: faint background hiss."""
    rng = np.random.default_rng(seed)
    return rng.normal(0.0, level, int(seconds * RATE))


def clap(amplitude=0.5, decay_ms=8.0, length_ms=60.0, seed=1):
    """A clap: a burst of broadband noise that dies away in a few ms."""
    rng = np.random.default_rng(seed)
    n = int(length_ms * RATE / 1000)
    t = np.arange(n) / RATE
    return amplitude * rng.normal(0.0, 1.0, n) * np.exp(-t / (decay_ms / 1000.0))


def place(track, sound, at_seconds):
    start = int(at_seconds * RATE)
    end = min(len(track), start + len(sound))
    track[start:end] += sound[: end - start]
    return track


def claps_at(times, total=3.0, background=0.002, amplitude=0.5):
    track = silence(total, background)
    for i, t in enumerate(times):
        place(track, clap(amplitude, seed=10 + i), t)
    return track


def voice(seconds, amplitude=0.4, f0=150.0):
    """Voiced speech: harmonics of f0 under a syllable-like envelope."""
    n = int(seconds * RATE)
    t = np.arange(n) / RATE
    sig = np.zeros(n)
    for k in range(1, 7):
        sig += np.sin(2 * np.pi * f0 * k * t) / k
    envelope = 0.6 + 0.4 * np.sin(2 * np.pi * 4.0 * t) ** 2  # ~4 syllables/s
    return amplitude * sig / np.max(np.abs(sig)) * envelope


def detect_double(audio, settings=None, block=800):
    det = DoubleClapDetector(settings or DetectorSettings())
    for i in range(0, len(audio), block):
        if det.feed(audio[i:i + block]):
            return True
    return False


def find_claps(audio, settings=None, block=800):
    det = ClapDetector(settings or DetectorSettings())
    found = []
    for i in range(0, len(audio), block):
        found += det.feed(audio[i:i + block])
    return found


class FeatureTests(unittest.TestCase):
    def test_noise_is_bright_and_low_tone_is_dull(self):
        rng = np.random.default_rng(0)
        _, noise_b = frame_features(rng.normal(0, 0.1, 160))
        t = np.arange(160) / RATE
        _, tone_b = frame_features(np.sin(2 * np.pi * 100 * t))
        self.assertGreater(noise_b, 1.0)
        self.assertLess(tone_b, 0.05)

    def test_rms_of_silence_is_zero(self):
        rms, _ = frame_features(np.zeros(160))
        self.assertEqual(rms, 0.0)


class SingleClapTests(unittest.TestCase):
    def test_one_clap_found_at_right_time(self):
        found = find_claps(claps_at([1.0]))
        self.assertEqual(len(found), 1)
        self.assertAlmostEqual(found[0], 1.0, delta=0.02)

    def test_silence_has_no_claps(self):
        self.assertEqual(find_claps(silence(3.0)), [])

    def test_quiet_tap_below_min_level_ignored(self):
        self.assertEqual(find_claps(claps_at([1.0], amplitude=0.01)), [])

    def test_block_size_does_not_change_result(self):
        audio = claps_at([0.7, 1.2, 2.0])
        results = [find_claps(audio, block=b) for b in (1, 37, 160, 800, 4096, len(audio))]
        for r in results[1:]:
            self.assertEqual(r, results[0])
        self.assertEqual(len(results[0]), 3)


class DoubleClapTests(unittest.TestCase):
    def test_double_clap_triggers(self):
        self.assertTrue(detect_double(claps_at([1.0, 1.4])))

    def test_fast_double_clap_triggers(self):
        self.assertTrue(detect_double(claps_at([1.0, 1.2])))

    def test_slow_double_clap_triggers(self):
        self.assertTrue(detect_double(claps_at([1.0, 1.75])))

    def test_single_clap_does_not_trigger(self):
        self.assertFalse(detect_double(claps_at([1.0])))

    def test_claps_too_far_apart_do_not_trigger(self):
        self.assertFalse(detect_double(claps_at([0.5, 2.0])))

    def test_claps_too_close_do_not_trigger(self):
        # 60 ms apart is one sound with an echo, not two claps.
        self.assertFalse(detect_double(claps_at([1.0, 1.06])))

    def test_lone_clap_then_pair_triggers(self):
        self.assertTrue(detect_double(claps_at([0.3, 1.8, 2.2], total=3.0)))

    def test_double_clap_in_noisy_room(self):
        audio = claps_at([1.0, 1.4], background=0.01, amplitude=0.6)
        self.assertTrue(detect_double(audio))

    def test_gap_limits_are_tunable(self):
        audio = claps_at([1.0, 2.2])
        self.assertFalse(detect_double(audio))
        self.assertTrue(detect_double(audio, DetectorSettings(max_gap_s=1.5)))


class RejectionTests(unittest.TestCase):
    def test_sustained_loud_noise_rejected(self):
        audio = silence(3.0)
        rng = np.random.default_rng(5)
        place(audio, rng.normal(0, 0.3, int(0.6 * RATE)), 1.0)
        self.assertEqual(find_claps(audio), [])
        self.assertFalse(detect_double(audio))

    def test_speech_rejected(self):
        audio = silence(4.0)
        place(audio, voice(0.5), 0.5)
        place(audio, voice(0.3, f0=210.0), 1.2)
        place(audio, voice(0.7), 2.0)
        self.assertEqual(find_claps(audio), [])
        self.assertFalse(detect_double(audio))

    def test_low_thumps_rejected(self):
        # Two quick knocks on the desk: short but with no high frequencies.
        audio = silence(3.0)
        t = np.arange(int(0.08 * RATE)) / RATE
        thump = 0.6 * np.sin(2 * np.pi * 70 * t) * np.exp(-t / 0.01)
        place(audio, thump, 1.0)
        place(audio, thump, 1.4)
        self.assertFalse(detect_double(audio))

    def test_clap_after_long_noise_still_counts(self):
        audio = silence(4.0)
        rng = np.random.default_rng(7)
        place(audio, rng.normal(0, 0.3, int(0.5 * RATE)), 0.5)
        place(audio, clap(seed=3), 2.0)
        place(audio, clap(seed=4), 2.4)
        self.assertTrue(detect_double(audio))

    def test_claps_during_speech_rejected(self):
        # Claps buried inside continuous speech are not separated from it.
        audio = silence(3.0)
        place(audio, voice(2.0), 0.5)
        place(audio, clap(amplitude=0.1, seed=2), 1.0)
        place(audio, clap(amplitude=0.1, seed=3), 1.4)
        self.assertFalse(detect_double(audio))


class SettingsTests(unittest.TestCase):
    def test_from_dict_ignores_unknown_and_casts(self):
        s = DetectorSettings.from_dict({"min_level": "0.1", "bogus": 1, "max_gap_s": 1})
        self.assertEqual(s.min_level, 0.1)
        self.assertIsInstance(s.max_gap_s, float)
        self.assertFalse(hasattr(s, "bogus"))

    def test_defaults_match_config_file(self):
        s = DetectorSettings.from_dict(DEFAULTS["detector"])
        base = DetectorSettings()
        for key in DEFAULTS["detector"]:
            self.assertEqual(getattr(s, key), getattr(base, key))


class CalibrationTests(unittest.TestCase):
    def test_suggests_settings_that_still_detect(self):
        quiet = silence(3.0, level=0.004)
        claps = claps_at([0.5, 1.6, 2.7, 3.8], total=6.0, background=0.004, amplitude=0.2)
        result = suggest_settings(quiet, claps)
        self.assertEqual(result["measured"]["claps_heard"], 4)
        s = DetectorSettings.from_dict(result)
        self.assertTrue(detect_double(claps_at([1.0, 1.4], background=0.004, amplitude=0.2), s))
        self.assertGreater(s.min_level, 0.004)

    def test_too_few_claps_raises(self):
        with self.assertRaises(ValueError):
            suggest_settings(silence(3.0), silence(6.0))


class LauncherTests(unittest.TestCase):
    def test_commands_from_defaults(self):
        cmds = build_commands(DEFAULTS)
        self.assertEqual(cmds[0], ["gnome-terminal"])
        self.assertEqual(cmds[1][0], "firefox")
        self.assertIn("https://claude.ai/messages", cmds[1])
        self.assertEqual(len(cmds), 2)

    def test_apps_and_empty_terminal(self):
        cfg = _merge(DEFAULTS, {"terminal": [], "apps": ["code", ["nautilus", "--new-window"]]})
        cmds = build_commands(cfg)
        self.assertEqual(cmds[0][0], "firefox")
        self.assertEqual(cmds[1], ["code"])
        self.assertEqual(cmds[2], ["nautilus", "--new-window"])


if __name__ == "__main__":
    unittest.main()


class NoisyMicTest(unittest.TestCase):
    """A mic that starts silent and then sits at a steady hum of ~0.03,
    above min_level (seen on a real Ubuntu laptop). Claps must still count."""

    def test_double_clap_over_steady_hum(self):
        rng = np.random.default_rng(7)
        hum = rng.normal(0.0, 1.0, int(4 * RATE))
        hum = np.convolve(hum, np.ones(40) / 40, mode="same")  # dull, low-pitched
        hum *= 0.03 / np.sqrt(np.mean(hum ** 2))
        audio = np.concatenate([np.zeros(int(0.05 * RATE)), hum])
        c1, c2 = clap(0.3, seed=3), clap(0.3, seed=4)
        a = int(2.0 * RATE)
        b = int(2.4 * RATE)
        audio[a:a + len(c1)] += c1
        audio[b:b + len(c2)] += c2
        det = DoubleClapDetector()
        heard = any(det.feed(audio[i:i + 512]) for i in range(0, len(audio), 512))
        self.assertTrue(heard, "claps heard at %s" % det.clap_times)

    def test_hum_alone_does_not_trigger(self):
        rng = np.random.default_rng(8)
        hum = rng.normal(0.0, 1.0, int(5 * RATE))
        hum = np.convolve(hum, np.ones(40) / 40, mode="same")
        hum *= 0.03 / np.sqrt(np.mean(hum ** 2))
        det = DoubleClapDetector()
        heard = any(det.feed(hum[i:i + 512]) for i in range(0, len(hum), 512))
        self.assertFalse(heard)
