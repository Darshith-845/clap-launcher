"""Loading and saving the user's config file (JSON)."""

import copy
import json
import os
from typing import Any, Dict

CONFIG_DIR = os.path.join(
    os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"),
    "clap-launcher",
)
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")

DEFAULTS: Dict[str, Any] = {
    # Wait this long after login before listening, so the desktop and
    # sound system are ready.
    "startup_delay_seconds": 3,
    # Stop listening (and free the mic) if no double clap comes in time.
    "listen_timeout_seconds": 120,
    # Show a small desktop notification while listening.
    "notify": True,
    # Command for the terminal. Use [] to skip it.
    "terminal": ["gnome-terminal"],
    # Browser command. The URLs below are added as tabs.
    "browser": ["firefox"],
    "urls": [
        "https://claude.ai/",
        "https://claude.ai/messages",
        "https://www.linkedin.com/feed/",
        "https://x.com/home",
        "https://www.youtube.com/",
        "https://mail.google.com/mail/u/0/",
    ],
    # Extra desktop apps, one command per entry, e.g. ["code"].
    "apps": [],
    # Microphone to use. null means the system default.
    "input_device": None,
    # Clap detection tuning. Run `clap-launcher calibrate --save` to set
    # min_level and min_brightness for your room and mic.
    "detector": {
        "min_level": 0.015,
        "rise_ratio": 4.0,
        "min_brightness": 0.10,
        "decay_ms": 200,
        "min_gap_s": 0.15,
        "max_gap_s": 1.0,
    },
}


def _merge(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    out = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _merge(out[key], value)
        else:
            out[key] = value
    return out


def load_config(path: str = CONFIG_PATH) -> Dict[str, Any]:
    """Return the config, filling in defaults for anything missing."""
    if not os.path.exists(path):
        return copy.deepcopy(DEFAULTS)
    with open(path, "r", encoding="utf-8") as fh:
        try:
            data = json.load(fh)
        except ValueError as exc:
            raise SystemExit(
                "Your config file has a typo (%s):\n  %s" % (exc, path)
            )
    if not isinstance(data, dict):
        raise SystemExit("Config must be a JSON object: %s" % path)
    return _merge(DEFAULTS, data)


def save_config(cfg: Dict[str, Any], path: str = CONFIG_PATH) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(cfg, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path)
