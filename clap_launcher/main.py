"""Command line: run (default), listen, calibrate, launch, devices."""

import argparse
import fcntl
import logging
import os
import queue
import shutil
import subprocess
import sys
import time
from typing import Any, Dict, Optional

import numpy as np

from clap_launcher import __version__
from clap_launcher.config import CONFIG_PATH, load_config, save_config
from clap_launcher.detector import (
    DetectorSettings,
    DoubleClapDetector,
    suggest_settings,
)
from clap_launcher.launcher import launch

STATE_DIR = os.path.join(
    os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"),
    "clap-launcher",
)
LOG_PATH = os.path.join(STATE_DIR, "clap-launcher.log")
LOCK_PATH = os.path.join(STATE_DIR, "lock")

PREFERRED_RATE = 16000
log = logging.getLogger("clap-launcher")


def _setup_logging(verbose: bool) -> None:
    os.makedirs(STATE_DIR, exist_ok=True)
    handlers = [logging.FileHandler(LOG_PATH)]  # type: list
    if sys.stderr.isatty() or verbose:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=handlers,
    )


def _notify(cfg: Dict[str, Any], text: str) -> None:
    if cfg.get("notify") and shutil.which("notify-send"):
        try:
            subprocess.Popen(
                ["notify-send", "-t", "4000", "Clap Launcher", text],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass


def _import_sounddevice():
    try:
        import sounddevice as sd  # noqa: WPS433
    except OSError:
        raise SystemExit(
            "PortAudio is missing. Install it with:\n"
            "  sudo apt install libportaudio2"
        )
    except ImportError:
        raise SystemExit(
            "sounddevice is not installed. Run ./install.sh again, or:\n"
            "  pip install sounddevice numpy"
        )
    return sd


class Mic:
    """Microphone stream that hands blocks of audio to the main thread.

    The stream is only open inside a ``with`` block, so the mic is freed
    as soon as listening stops.
    """

    def __init__(self, device: Optional[Any] = None, retries: int = 10) -> None:
        self.sd = _import_sounddevice()
        self.device = device
        self.retries = retries
        self.q: "queue.Queue[np.ndarray]" = queue.Queue()
        self.stream = None
        self.sample_rate = PREFERRED_RATE

    def _callback(self, indata, frames, time_info, status) -> None:
        if status:
            log.debug("audio status: %s", status)
        self.q.put(indata[:, 0].copy())

    def _open(self, rate: int):
        return self.sd.InputStream(
            samplerate=rate,
            channels=1,
            dtype="float32",
            blocksize=int(rate * 0.05),
            device=self.device,
            callback=self._callback,
        )

    def __enter__(self) -> "Mic":
        last_error = None
        # At login the sound server can take a few seconds to come up.
        for attempt in range(self.retries):
            for rate in (PREFERRED_RATE, None):
                try:
                    if rate is None:
                        info = self.sd.query_devices(self.device, "input")
                        rate = int(info["default_samplerate"])
                    stream = self._open(rate)
                    stream.start()
                    self.stream = stream
                    self.sample_rate = rate
                    log.debug("mic open at %d Hz", rate)
                    return self
                except Exception as exc:  # PortAudioError, ValueError
                    last_error = exc
            time.sleep(2)
        raise SystemExit("Could not open the microphone: %s" % last_error)

    def __exit__(self, *exc) -> None:
        if self.stream is not None:
            self.stream.stop()
            self.stream.close()
            self.stream = None
            log.debug("mic closed")

    def read(self, timeout: float = 0.5) -> Optional[np.ndarray]:
        try:
            return self.q.get(timeout=timeout)
        except queue.Empty:
            return None

    def record(self, seconds: float) -> np.ndarray:
        chunks = []
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            block = self.read(0.2)
            if block is not None:
                chunks.append(block)
        return np.concatenate(chunks) if chunks else np.zeros(0)


def _settings(cfg: Dict[str, Any], rate: int) -> DetectorSettings:
    s = DetectorSettings.from_dict(cfg.get("detector"))
    s.sample_rate = rate
    return s


def wait_for_double_clap(cfg: Dict[str, Any], timeout: float, show_levels: bool = False) -> bool:
    """Listen until a double clap or the timeout. The mic is closed on return."""
    with Mic(cfg.get("input_device")) as mic:
        det = DoubleClapDetector(_settings(cfg, mic.sample_rate))
        end = time.monotonic() + timeout
        last_print = 0.0
        while time.monotonic() < end:
            block = mic.read()
            if block is None:
                continue
            n_before = len(det.clap_times)
            if det.feed(block):
                log.info("Double clap heard")
                return True
            if len(det.clap_times) > n_before:
                log.info("Clap at %.2fs", det.clap_times[-1])
            if show_levels and time.monotonic() - last_print > 0.25:
                last_print = time.monotonic()
                c = det.claps
                floor = c.floor or 0.0
                bar = "#" * min(40, int(c.last_rms * 400))
                print(
                    "level %.4f  background %.4f  brightness %.2f  %s"
                    % (c.last_rms, floor, c.last_brightness, bar),
                    flush=True,
                )
    log.info("No double clap within %ds, stopped listening", timeout)
    return False


def _single_instance():
    os.makedirs(STATE_DIR, exist_ok=True)
    fh = open(LOCK_PATH, "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return None
    return fh


def cmd_run(cfg: Dict[str, Any], args) -> int:
    lock = _single_instance()
    if lock is None:
        log.info("Already running, exiting")
        return 0
    delay = 0 if args.no_delay else float(cfg.get("startup_delay_seconds", 0))
    if delay > 0:
        time.sleep(delay)
    timeout = float(cfg.get("listen_timeout_seconds", 120))
    _notify(cfg, "Clap twice to open your workspace")
    log.info("Listening for a double clap (up to %ds)", timeout)
    if wait_for_double_clap(cfg, timeout):
        launch(cfg, dry_run=args.dry_run)
    return 0


def cmd_listen(cfg: Dict[str, Any], args) -> int:
    print("Listening for %ds. Clap twice. Ctrl+C to stop." % args.seconds)
    try:
        heard = wait_for_double_clap(cfg, args.seconds, show_levels=True)
    except KeyboardInterrupt:
        return 1
    print("DOUBLE CLAP!" if heard else "No double clap heard.")
    if heard and args.launch:
        launch(cfg)
    return 0 if heard else 1


def cmd_calibrate(cfg: Dict[str, Any], args) -> int:
    with Mic(cfg.get("input_device")) as mic:
        print("Step 1: stay quiet for 3 seconds...", flush=True)
        mic.record(0.5)  # let the stream settle
        quiet = mic.record(3.0)
        print("Step 2: clap 4 times, about one second apart (6 seconds)...", flush=True)
        claps = mic.record(6.0)
        rate = mic.sample_rate
    try:
        result = suggest_settings(quiet, claps, _settings(cfg, rate))
    except ValueError as exc:
        print("Calibration failed:", exc)
        return 1
    m = result["measured"]
    print("Heard %d claps." % m["claps_heard"])
    print("  background level   %.5f" % m["background_level"])
    print("  weakest clap level %.4f" % m["weakest_clap_level"])
    print("  least bright clap  %.3f" % m["least_bright_clap"])
    print("Suggested: min_level=%s  min_brightness=%s" % (result["min_level"], result["min_brightness"]))
    if args.save:
        cfg.setdefault("detector", {})
        cfg["detector"]["min_level"] = result["min_level"]
        cfg["detector"]["min_brightness"] = result["min_brightness"]
        save_config(cfg)
        print("Saved to", CONFIG_PATH)
    else:
        print("Run again with --save to store these.")
    return 0


def cmd_launch(cfg: Dict[str, Any], args) -> int:
    launch(cfg, dry_run=args.dry_run)
    return 0


def cmd_devices(cfg: Dict[str, Any], args) -> int:
    sd = _import_sounddevice()
    print(sd.query_devices())
    print("\nConfig file:", CONFIG_PATH)
    return 0


def main(argv=None) -> int:
    p = argparse.ArgumentParser(
        prog="clap-launcher",
        description="Clap twice after login to open your workspace.",
    )
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("-v", "--verbose", action="store_true", help="more logging")
    sub = p.add_subparsers(dest="command")

    r = sub.add_parser("run", help="what autostart runs: wait, listen, launch")
    r.add_argument("--dry-run", action="store_true", help="print instead of opening")
    r.add_argument("--no-delay", action="store_true", help="skip the startup delay")

    l = sub.add_parser("listen", help="test the clap detection with live levels")
    l.add_argument("--seconds", type=int, default=30)
    l.add_argument("--launch", action="store_true", help="also open everything on success")

    c = sub.add_parser("calibrate", help="measure your room and suggest settings")
    c.add_argument("--save", action="store_true", help="write the settings to your config")

    la = sub.add_parser("launch", help="open everything now, no clap needed")
    la.add_argument("--dry-run", action="store_true", help="print instead of opening")

    sub.add_parser("devices", help="list microphones")

    args = p.parse_args(argv)
    _setup_logging(args.verbose)
    cfg = load_config()

    command = args.command or "run"
    if command == "run" and not hasattr(args, "dry_run"):
        args.dry_run = False
        args.no_delay = False
    handlers = {
        "run": cmd_run,
        "listen": cmd_listen,
        "calibrate": cmd_calibrate,
        "launch": cmd_launch,
        "devices": cmd_devices,
    }
    return handlers[command](cfg, args)


if __name__ == "__main__":
    raise SystemExit(main())
