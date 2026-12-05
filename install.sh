#!/bin/sh
# Install the eye wallpaper for the current user and start it on every Hyprland login.
#   ./install.sh              install + start now
#   ./install.sh --uninstall  remove autostart and the launcher link
set -e
DIR=$(cd "$(dirname "$0")" && pwd)
BIN="$HOME/.local/bin/eye-wallpaper"
CONF="${XDG_CONFIG_HOME:-$HOME/.config}/hypr/hyprland.conf"
BEGIN="# >>> ascii-eye-wallpaper >>>"
END="# <<< ascii-eye-wallpaper <<<"

if [ "$1" = "--uninstall" ]; then
    "$DIR/eye-wallpaper" --stop || true
    [ -f "$CONF" ] && sed -i "/^$BEGIN\$/,/^$END\$/d" "$CONF"
    [ -L "$BIN" ] && rm -f "$BIN"
    echo "Uninstalled. Your normal wallpaper stays."
    exit 0
fi

chmod +x "$DIR/eye-wallpaper"
mkdir -p "$(dirname "$BIN")"
ln -sf "$DIR/eye-wallpaper" "$BIN"
echo "Launcher: $BIN"

if [ ! -f "$CONF" ]; then
    echo "No $CONF - add this to your compositor's autostart yourself:"
    echo "  $BIN --start"
elif grep -qF "$BEGIN" "$CONF"; then
    echo "Autostart already in $CONF"
else
    # delay so the regular wallpaper daemon and the bar come up first
    printf '\n%s\nexec-once = sleep 3 && %s --start\n%s\n' "$BEGIN" "$BIN" "$END" >> "$CONF"
    echo "Autostart added to $CONF"
fi

if [ -n "$WAYLAND_DISPLAY" ]; then
    setsid -f "$BIN" --start
    echo "Started."
fi
