#!/usr/bin/env bash
# Removes Clap Launcher. Your config is kept unless you pass --all.
set -euo pipefail
CONF_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/clap-launcher"
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/autostart/clap-launcher.desktop"
rm -f "$HOME/.local/bin/clap-launcher"
rm -rf "$HOME/.local/share/clap-launcher"
rm -rf "${XDG_CACHE_HOME:-$HOME/.cache}/clap-launcher"
if [ "${1:-}" = "--all" ]; then
  rm -rf "$CONF_DIR"
  echo "Removed Clap Launcher and its settings."
else
  echo "Removed Clap Launcher. Your settings are still in $CONF_DIR (use --all to remove them too)."
fi
