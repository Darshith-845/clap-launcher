# Clap Launcher

Log in, clap twice, and your workspace opens: a terminal plus Firefox with
Claude, Claude Duet, LinkedIn, X, YouTube and Gmail as tabs.

Works on Ubuntu 20.04 and 22.04 (Python 3.8 or newer).

## How it works

1. After you log in with your password, Ubuntu starts `clap-launcher run`
   from `~/.config/autostart`.
2. It waits 3 seconds, shows a small "Clap twice" notification, and listens
   to the mic.
3. On a double clap it **closes the mic first**, then opens everything and
   exits. If no double clap comes within 2 minutes, it closes the mic and
   exits without opening anything.

It never records or saves audio. The mic is only open during that short
listening window after login.

### What counts as a clap

Every 10 ms of audio is checked for three things:

- **Loud:** well above the room's background level (which it keeps
  measuring) and above `min_level`.
- **Sharp:** it fades back down within about 120 ms. Talking, music and fans
  stay loud longer, so they are ignored.
- **Bright:** a clap has lots of high-frequency sound. A knock on the desk
  or a voice doesn't, so they are ignored too.

Two claps between 0.15 s and 0.8 s apart make a double clap.

## Install

```bash
# 1. Two Ubuntu packages (only needed once)
sudo apt install python3-venv libportaudio2

# 2. From inside this folder
chmod +x install.sh uninstall.sh
./install.sh
```

`install.sh` only touches your own user folders:

| What | Where |
|---|---|
| App and its own Python environment | `~/.local/share/clap-launcher/` |
| Your settings | `~/.config/clap-launcher/config.json` |
| The `clap-launcher` command | `~/.local/bin/clap-launcher` |
| Start after login | `~/.config/autostart/clap-launcher.desktop` |

If `clap-launcher` says "command not found", open a new terminal (Ubuntu adds
`~/.local/bin` to your PATH once it exists), or use
`~/.local/share/clap-launcher/run.sh` instead.

## Test it

```bash
clap-launcher launch --dry-run   # prints what would open, opens nothing
clap-launcher launch             # opens everything now, no clap needed
clap-launcher listen             # live mic levels, clap twice to test
clap-launcher listen --launch    # same, and opens everything on success
```

In `listen` you see lines like:

```
level 0.0031  background 0.0029  brightness 1.95
level 0.2140  background 0.0030  brightness 0.62  ######################
```

Then log out, log back in, and clap twice.

## Tune it

If it misses your claps or reacts to other sounds, let it measure your room:

```bash
clap-launcher calibrate          # stay quiet 3 s, then clap 4 times
clap-launcher calibrate --save   # same, and saves the result
```

Or edit `~/.config/clap-launcher/config.json` by hand:

| Setting | Default | Change it when |
|---|---|---|
| `min_level` | 0.015 | Misses soft claps: lower it. Reacts to small noises: raise it. |
| `rise_ratio` | 6.0 | Noisy room triggers it: raise it (8 to 10). |
| `min_brightness` | 0.15 | Misses claps: lower it (0.08). Reacts to knocks or voices: raise it. |
| `decay_ms` | 120 | Echoey room misses claps: raise it (150 to 200). |
| `min_gap_s` / `max_gap_s` | 0.15 / 0.8 | You clap faster or slower than this. |
| `listen_timeout_seconds` | 120 | How long it listens after login. |
| `startup_delay_seconds` | 3 | Raise it if the mic isn't ready right after login. |
| `notify` | true | `false` hides the "Clap twice" popup. |
| `input_device` | null | A mic number or name from `clap-launcher devices`. |

## Change what opens

All in `~/.config/clap-launcher/config.json`:

```json
"terminal": ["gnome-terminal"],
"browser": ["firefox"],
"urls": [
  "https://claude.ai/",
  "https://claude.ai/messages",
  "https://www.linkedin.com/feed/",
  "https://x.com/home",
  "https://www.youtube.com/",
  "https://mail.google.com/mail/u/0/"
],
"apps": ["code", ["nautilus", "--new-window"]]
```

- Add or remove lines in `urls`. Each one becomes a Firefox tab.
- `apps` takes any command you'd type in a terminal, as a string or a list.
- Set `"terminal": []` to skip the terminal.
- No need to reinstall after editing. The next login uses the new settings.
- If the file has a typo, `clap-launcher launch --dry-run` tells you.

## Turn it off

- **For a while:** open **Startup Applications** and untick *Clap Launcher*.
  Or set `X-GNOME-Autostart-enabled=false` in
  `~/.config/autostart/clap-launcher.desktop`.
- **For good:** `./uninstall.sh` (keeps your settings) or
  `./uninstall.sh --all` (removes them too).

## Run the tests

```bash
python3 -m pip install --user numpy    # if you don't have it
python3 -m unittest discover -s tests -v
```

The 28 tests use made-up audio: single and double claps, claps too close or
too far apart, claps in a noisy room, talking, long loud noise, desk knocks,
calibration, and a fake mic that checks the mic gets closed afterwards.

## Problems

- **Log file:** `~/.cache/clap-launcher/clap-launcher.log` shows each clap it
  heard and what it opened.
- **"PortAudio is missing":** `sudo apt install libportaudio2`.
- **"Could not open the microphone":** check Settings > Sound > Input, then
  `clap-launcher devices` and set `input_device`.
- **Nothing happens at login:** run `clap-launcher run --no-delay` in a
  terminal and watch the output.

## Project layout

```
clap_launcher/
  detector.py   clap detection (pure numpy, no mic code)
  main.py       mic, listening loop and commands
  launcher.py   opens the terminal, tabs and apps
  config.py     reads and saves config.json
tests/
  test_detector.py  detection tests with synthetic audio
  test_listen.py    listening loop with a fake mic
install.sh, uninstall.sh, config.example.json, requirements.txt
```
