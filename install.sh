#!/usr/bin/env bash
# Installs Clap Launcher for your user only (no sudo needed here).
#   - app + its own Python environment: ~/.local/share/clap-launcher
#   - your settings:                   ~/.config/clap-launcher/config.json
#   - command:                         ~/.local/bin/clap-launcher
#   - starts after login:              ~/.config/autostart/clap-launcher.desktop
set -euo pipefail

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEST="$HOME/.local/share/clap-launcher"
CONF_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/clap-launcher"
AUTOSTART_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/autostart"
BIN_DIR="$HOME/.local/bin"

say() { printf '\n==> %s\n' "$*"; }

say "Checking what Ubuntu needs"
missing=()
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' \
  || { echo "Python 3.8 or newer is needed."; exit 1; }
python3 -c 'import venv, ensurepip' 2>/dev/null || missing+=(python3-venv)
ldconfig -p 2>/dev/null | grep libportaudio.so.2 >/dev/null || missing+=(libportaudio2)
if [ "${#missing[@]}" -gt 0 ]; then
  echo "Please install these first, then run ./install.sh again:"
  echo "  sudo apt install ${missing[*]}"
  exit 1
fi

say "Copying the app to $DEST"
mkdir -p "$DEST"
rm -rf "$DEST/app"
mkdir -p "$DEST/app"
cp -r "$SRC/clap_launcher" "$DEST/app/"
find "$DEST/app" -name '__pycache__' -type d -prune -exec rm -rf {} +

say "Setting up its Python environment (numpy, sounddevice)"
if [ ! -x "$DEST/venv/bin/python" ]; then
  python3 -m venv "$DEST/venv"
fi
"$DEST/venv/bin/python" -m pip install --quiet --upgrade pip
"$DEST/venv/bin/python" -m pip install --quiet -r "$SRC/requirements.txt"

cat > "$DEST/run.sh" <<RUN
#!/usr/bin/env bash
cd "$DEST/app" && exec "$DEST/venv/bin/python" -m clap_launcher "\$@"
RUN
chmod +x "$DEST/run.sh"

mkdir -p "$BIN_DIR"
ln -sf "$DEST/run.sh" "$BIN_DIR/clap-launcher"

say "Your settings"
mkdir -p "$CONF_DIR"
if [ -f "$CONF_DIR/config.json" ]; then
  echo "Keeping your existing $CONF_DIR/config.json"
else
  cp "$SRC/config.example.json" "$CONF_DIR/config.json"
  echo "Created $CONF_DIR/config.json"
fi

say "Turning on start after login"
mkdir -p "$AUTOSTART_DIR"
cat > "$AUTOSTART_DIR/clap-launcher.desktop" <<DESK
[Desktop Entry]
Type=Application
Name=Clap Launcher
Comment=Clap twice after login to open your workspace
Exec=$DEST/run.sh run
Icon=audio-input-microphone
Terminal=false
NoDisplay=false
X-GNOME-Autostart-enabled=true
X-GNOME-Autostart-Delay=2
DESK

say "Done"
cat <<MSG
Next steps:
  1. Try it now:        clap-launcher listen
  2. Tune it (optional): clap-launcher calibrate --save
  3. Log out and back in, then clap twice.

If 'clap-launcher' is "command not found", open a new terminal, or use:
  $DEST/run.sh listen
MSG
