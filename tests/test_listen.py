"""End-to-end test of the listening loop with a fake microphone.

A fake `sounddevice` module plays synthetic audio into the real Mic class,
so this checks the queue, the detector and that the mic is closed after.
"""

import os
import sys
import threading
import time
import types
import unittest

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))

from test_detector import RATE, claps_at, silence  # noqa: E402


class FakeStream:
    instances = []

    def __init__(self, samplerate, channels, dtype, blocksize, device, callback):
        self.rate = samplerate
        self.block = blocksize
        self.callback = callback
        self.running = False
        self.closed = False
        self._thread = None
        FakeStream.instances.append(self)

    def start(self):
        self.running = True
        self._thread = threading.Thread(target=self._play, daemon=True)
        self._thread.start()

    def _play(self):
        audio = FakeStream.audio.astype(np.float32)
        i = 0
        while self.running and i < len(audio):
            block = audio[i:i + self.block].reshape(-1, 1)
            self.callback(block, len(block), None, None)
            i += self.block
            time.sleep(0.001)  # faster than real time

    def stop(self):
        self.running = False
        if self._thread is not None:
            self._thread.join(timeout=2)

    def close(self):
        self.closed = True


def install_fake_sounddevice(audio):
    fake = types.ModuleType("sounddevice")
    fake.InputStream = FakeStream
    fake.query_devices = lambda *a, **k: {"default_samplerate": RATE}
    FakeStream.audio = audio
    FakeStream.instances = []
    sys.modules["sounddevice"] = fake


class ListenLoopTests(unittest.TestCase):
    def tearDown(self):
        sys.modules.pop("sounddevice", None)

    def test_double_clap_heard_and_mic_closed(self):
        from clap_launcher.config import DEFAULTS
        from clap_launcher.main import wait_for_double_clap

        install_fake_sounddevice(claps_at([1.0, 1.4], total=4.0))
        self.assertTrue(wait_for_double_clap(DEFAULTS, timeout=10))
        stream = FakeStream.instances[-1]
        self.assertTrue(stream.closed)
        self.assertFalse(stream.running)

    def test_timeout_without_claps_closes_mic(self):
        from clap_launcher.config import DEFAULTS
        from clap_launcher.main import wait_for_double_clap

        install_fake_sounddevice(silence(2.0))
        self.assertFalse(wait_for_double_clap(DEFAULTS, timeout=1.5))
        self.assertTrue(FakeStream.instances[-1].closed)


if __name__ == "__main__":
    unittest.main()
