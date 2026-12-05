#!/bin/sh
# Install the eye wallpaper for the current user and start it on every Hyprland login.
#   ./install.sh              install + start now
#   ./install.sh --uninstall  remove autostart and the launcher link
set -e
DIR=$(cd "$(dirname "$0")" && pwd)
BIN="$HOME/.local/bin/eye-wallpaper"
HYPR="${XDG_CONFIG_HOME:-$HOME/.config}/hypr"
CONF="$HYPR/hyprland.conf"
LUA="$HYPR/hyprland.lua"          # Hyprland >= 0.55 Lua config (used instead of .conf when present)
TAG="-- ascii-eye-wallpaper"
BEGIN="# >>> ascii-eye-wallpaper >>>"
END="# <<< ascii-eye-wallpaper <<<"

if [ "$1" = "--uninstall" ]; then
    "$DIR/eye-wallpaper" --stop || true
    [ -f "$CONF" ] && sed -i "/^$BEGIN\$/,/^$END\$/d" "$CONF"
    [ -f "$LUA" ] && sed -i "/ascii-eye-wallpaper\$/d" "$LUA"
    [ -L "$BIN" ] && rm -f "$BIN"
    echo "Uninstalled. Your normal wallpaper stays."
    exit 0
fi

chmod +x "$DIR/eye-wallpaper"
mkdir -p "$(dirname "$BIN")"
ln -sf "$DIR/eye-wallpaper" "$BIN"
echo "Launcher: $BIN"

if [ -f "$LUA" ]; then
    if grep -qF -e "$TAG" "$LUA"; then
        echo "Autostart already in $LUA"
    elif grep -q 'hl.on("hyprland.start", function()' "$LUA"; then
        sed -i '0,/hl.on("hyprland.start", function()/s||&\n    hl.exec_cmd("sleep 3 \&\& '"$BIN"' --start") '"$TAG"'|' "$LUA"
        echo "Autostart added to $LUA (note: Hyprland reloads its config on save)"
    else
        printf '\nhl.on("hyprland.start", function() %s\n    hl.exec_cmd("sleep 3 && %s --start") %s\nend) %s\n' "$TAG" "$BIN" "$TAG" "$TAG" >> "$LUA"
        echo "Autostart added to $LUA"
    fi
elif [ ! -f "$CONF" ]; then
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
