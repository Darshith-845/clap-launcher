"""Opens the terminal, browser tabs and apps."""

import logging
import shutil
import subprocess
from typing import Any, Dict, List

log = logging.getLogger("clap-launcher")


def build_commands(cfg: Dict[str, Any]) -> List[List[str]]:
    """Turn the config into the list of commands to start."""
    cmds: List[List[str]] = []
    terminal = list(cfg.get("terminal") or [])
    if terminal:
        cmds.append(terminal)
    browser = list(cfg.get("browser") or [])
    urls = [u for u in (cfg.get("urls") or []) if u]
    if browser and urls:
        # `firefox url1 url2 ...` opens every URL as a tab. If Firefox is
        # already open, the tabs go into the open window.
        cmds.append(browser + urls)
    for app in cfg.get("apps") or []:
        if isinstance(app, str):
            app = [app]
        if app:
            cmds.append(list(app))
    return cmds


def launch(cfg: Dict[str, Any], dry_run: bool = False) -> int:
    """Start everything. Returns how many commands were started."""
    started = 0
    for cmd in build_commands(cfg):
        if dry_run:
            print("would run:", " ".join(cmd))
            continue
        if shutil.which(cmd[0]) is None:
            log.warning("Not found, skipping: %s", cmd[0])
            continue
        try:
            subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,  # keeps running after we exit
            )
            started += 1
            log.info("Started: %s", cmd[0])
        except OSError as exc:
            log.warning("Could not start %s: %s", cmd[0], exc)
    return started
