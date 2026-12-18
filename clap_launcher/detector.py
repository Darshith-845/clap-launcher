"""Clap detection on raw audio.

This module has no audio-device code, so it can be tested with synthetic
audio. Feed it mono float samples (full scale = 1.0) in blocks of any size.

How a clap is recognised, frame by frame (10 ms frames by default):

1. Loud enough: the frame's RMS level is above ``min_level`` AND at least
   ``rise_ratio`` times the background level (which adapts slowly to the room).
2. Bright: claps are broadband, so a lot of their energy is high-frequency.
   "Brightness" is energy of the first difference / energy of the signal.
   White noise gives about 2, a voice or a low thump gives well under 0.2.
3. Short: after the onset the level must fall below ``decay_fraction`` of
   its peak within ``decay_ms``. Speech, music and sustained noise stay
   loud for longer and are rejected.

Two claps whose onsets are between ``min_gap_s`` and ``max_gap_s`` apart
make a double clap.
"""

from dataclasses import dataclass, fields
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

_EPS = 1e-12


@dataclass
class DetectorSettings:
    sample_rate: int = 16000
    frame_ms: float = 10.0
    # Absolute RMS level (0..1) a clap frame must reach.
    min_level: float = 0.015
    # A clap frame must be this many times louder than the background.
    rise_ratio: float = 4.0
    # High-frequency share a clap onset must have (white noise ~2, voice <0.2).
    min_brightness: float = 0.10
    # Level must drop below decay_fraction * peak within decay_ms.
    decay_ms: float = 200.0
    decay_fraction: float = 0.3
    # Ignore new onsets for this long after a clap (echo, ringing).
    refractory_ms: float = 120.0
    # Time between the two claps of a double clap.
    min_gap_s: float = 0.15
    max_gap_s: float = 1.0
    # How fast the background level follows the room (0..1 per frame).
    floor_alpha: float = 0.02
    # Background level never assumed to be quieter than this.
    min_floor: float = 1e-4

    @property
    def frame_len(self) -> int:
        return max(16, int(round(self.sample_rate * self.frame_ms / 1000.0)))

    @classmethod
    def from_dict(cls, data: Optional[Dict[str, Any]]) -> "DetectorSettings":
        """Build settings from a dict, ignoring unknown keys."""
        known = {f.name for f in fields(cls)}
        kwargs = {}
        for key, value in (data or {}).items():
            if key in known:
                kwargs[key] = type(getattr(cls, key))(value)
        return cls(**kwargs)


def frame_features(frame: np.ndarray) -> Tuple[float, float]:
    """Return (rms, brightness) for one frame of samples."""
    x = np.asarray(frame, dtype=np.float64)
    energy = float(np.dot(x, x))
    rms = (energy / max(len(x), 1)) ** 0.5
    d = np.diff(x)
    brightness = float(np.dot(d, d)) / (energy + _EPS)
    return rms, brightness


class ClapDetector:
    """Finds single claps in a stream of audio. Returns clap onset times (s)."""

    def __init__(self, settings: Optional[DetectorSettings] = None) -> None:
        self.s = settings or DetectorSettings()
        self._buf = np.zeros(0, dtype=np.float64)
        self._frame_index = 0
        self.floor: Optional[float] = None
        self._cand_start: Optional[float] = None
        self._cand_peak = 0.0
        self._cand_bright = 0.0
        self._refractory_until = -1.0
        self._busy = False  # inside a long loud sound that was rejected
        self._warmup: List[float] = []  # first frames, to learn the room
        self.last_rms = 0.0
        self.last_brightness = 0.0

    @property
    def time(self) -> float:
        """Seconds of audio processed so far (in whole frames)."""
        return self._frame_index * self.s.frame_len / float(self.s.sample_rate)

    def feed(self, samples: np.ndarray) -> List[float]:
        """Feed a block of mono samples. Returns onset times of claps found."""
        samples = np.asarray(samples, dtype=np.float64).reshape(-1)
        if self._buf.size:
            samples = np.concatenate([self._buf, samples])
        n = self.s.frame_len
        whole = (len(samples) // n) * n
        claps: List[float] = []
        for start in range(0, whole, n):
            t = self._frame_index * n / float(self.s.sample_rate)
            self._frame_index += 1
            rms, bright = frame_features(samples[start:start + n])
            self.last_rms, self.last_brightness = rms, bright
            clap = self._step(t, rms, bright)
            if clap is not None:
                claps.append(clap)
        self._buf = samples[whole:].copy()
        return claps

    # --- internal ------------------------------------------------------

    def _threshold(self) -> float:
        floor = self.floor if self.floor is not None else self.s.min_floor
        return max(self.s.min_level, floor * self.s.rise_ratio)

    def _update_floor(self, rms: float) -> None:
        rms = max(rms, self.s.min_floor)
        if self.floor is None:
            self.floor = rms
        else:
            a = self.s.floor_alpha
            self.floor = (1.0 - a) * self.floor + a * rms

    def _step(self, t: float, rms: float, bright: float) -> Optional[float]:
        s = self.s

        # Waiting to see whether a candidate onset decays fast like a clap.
        if self._cand_start is not None:
            if rms >= self._cand_peak * 0.5:
                # Judge brightness only on the loud part of the sound.
                self._cand_bright = max(self._cand_bright, bright)
            self._cand_peak = max(self._cand_peak, rms)
            # Faded: well below its peak, or back near the room's own level.
            floor = self.floor if self.floor is not None else s.min_floor
            fade_to = max(self._cand_peak * s.decay_fraction,
                          min(floor * 2.0, self._cand_peak * 0.5))
            if rms <= fade_to:
                onset = self._cand_start
                self._cand_start = None
                self._refractory_until = onset + s.refractory_ms / 1000.0
                if self._cand_bright >= s.min_brightness:
                    return onset
                # Short but dull: a knock on the desk, not a clap.
                return None
            if t - self._cand_start > s.decay_ms / 1000.0:
                # Stayed loud too long: speech, music, a fan... not a clap.
                self._cand_start = None
                self._busy = True
            return None

        thresh = self._threshold()

        if self._busy:
            # A long sound, or a noisy room/mic. Keep learning the background
            # (so steady hiss or a fan raises it) and come back once the
            # level is under the threshold again.
            # Cap each step so a loud clap can't drag the background up.
            cur = self.floor if self.floor is not None else rms
            self._update_floor(min(rms, cur * 1.5))
            if rms < self._threshold():
                self._busy = False
            return None

        if t < self._refractory_until:
            return None

        if self.floor is None:
            # The first ~0.3 s only learn the background level. The mic often
            # starts with a few silent frames, so use the median, not frame 1.
            self._warmup.append(max(rms, s.min_floor))
            if len(self._warmup) >= 30:
                self.floor = float(np.median(self._warmup))
                self._warmup = []
            return None

        if rms >= thresh:
            # Possible clap. Decide once we see how fast it fades.
            self._cand_start = t
            self._cand_peak = rms
            self._cand_bright = bright
            return None

        self._update_floor(rms)
        return None


class DoubleClapDetector:
    """Wraps ClapDetector and reports when two claps come in quick succession."""

    def __init__(self, settings: Optional[DetectorSettings] = None) -> None:
        self.s = settings or DetectorSettings()
        self.claps = ClapDetector(self.s)
        self._last_clap: Optional[float] = None
        self.clap_times: List[float] = []

    def feed(self, samples: np.ndarray) -> bool:
        """Feed audio. Returns True once a double clap has been heard."""
        triggered = False
        for t in self.claps.feed(samples):
            self.clap_times.append(t)
            if self._last_clap is not None:
                gap = t - self._last_clap
                if self.s.min_gap_s <= gap <= self.s.max_gap_s:
                    triggered = True
                    self._last_clap = None
                    continue
            self._last_clap = t
        return triggered


# --- calibration -------------------------------------------------------


def _frames(audio: np.ndarray, frame_len: int) -> np.ndarray:
    audio = np.asarray(audio, dtype=np.float64).reshape(-1)
    whole = (len(audio) // frame_len) * frame_len
    return audio[:whole].reshape(-1, frame_len)


def suggest_settings(
    quiet: np.ndarray,
    claps: np.ndarray,
    base: Optional[DetectorSettings] = None,
) -> Dict[str, Any]:
    """Suggest min_level and min_brightness from a recording of the room.

    ``quiet`` is a few seconds of normal background sound, ``claps`` is a
    few seconds with single claps a little apart. Returns a dict with the
    suggested settings plus what was measured. Raises ValueError if fewer
    than two claps could be found.
    """
    s = base or DetectorSettings()
    n = s.frame_len
    qf = _frames(quiet, n)
    if len(qf) == 0:
        raise ValueError("Quiet recording is empty.")
    quiet_rms = np.sqrt(np.mean(qf ** 2, axis=1))
    floor = float(max(np.percentile(quiet_rms, 90), s.min_floor))

    cf = _frames(claps, n)
    rms = np.sqrt(np.mean(cf ** 2, axis=1))
    bright = np.array([frame_features(f)[1] for f in cf])

    peaks: List[Tuple[float, float]] = []
    min_sep = max(1, int(0.15 * s.sample_rate / n))
    loud = rms > max(floor * 4.0, 0.005)
    i = 0
    while i < len(rms):
        if loud[i]:
            j = min(len(rms), i + min_sep)
            k = i + int(np.argmax(rms[i:j]))
            # Brightness of the onset frames (first loud frame and the peak).
            b = float(max(bright[i], bright[k]))
            peaks.append((float(rms[k]), b))
            # Skip past this clap's tail.
            i = j
            while i < len(rms) and rms[i] > rms[k] * 0.3:
                i += 1
        else:
            i += 1

    if len(peaks) < 2:
        raise ValueError(
            "Heard %d clap(s). Clap closer to the laptop, a bit harder, "
            "with about a second between claps." % len(peaks)
        )

    weakest = min(p[0] for p in peaks)
    dullest = min(p[1] for p in peaks)
    min_level = max(floor * 3.0, weakest * 0.4, 0.002)
    min_brightness = float(np.clip(dullest * 0.5, 0.05, 0.6))
    return {
        "min_level": round(min_level, 4),
        "min_brightness": round(min_brightness, 3),
        "measured": {
            "background_level": round(floor, 5),
            "claps_heard": len(peaks),
            "weakest_clap_level": round(weakest, 4),
            "least_bright_clap": round(dullest, 3),
        },
    }
