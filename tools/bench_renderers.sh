#!/bin/sh
# CPU of the wallpaper under different GTK renderers (12 s each)
cd "$HOME/eye-wallpaper"
for r in default cairo gl vulkan; do
    if [ "$r" = default ]; then unset GSK_RENDERER; else export GSK_RENDERER=$r; fi
    LD_PRELOAD=/usr/lib/libgtk4-layer-shell.so python3 eye_linux.py >/dev/null 2>&1 &
    P=$!
    sleep 8
    a=$(awk '{print $14+$15}' /proc/$P/stat); sleep 12; b=$(awk '{print $14+$15}' /proc/$P/stat)
    echo "$r cpu% $(( (b-a)/12 ))"
    kill $P; wait $P 2>/dev/null; sleep 1
done
