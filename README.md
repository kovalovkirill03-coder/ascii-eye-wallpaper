# ASCII Eye Wallpaper

A live wallpaper: a huge crimson eye drawn from ASCII characters that **follows your cursor**. It blinks, its pupil dilates when you go idle and narrows when you move fast, it glances around on its own, and it glitches now and then. Every monitor gets its own big eye with a few smaller ones around it, each blinking and glancing around on its own. Colours and eye styles are configurable: human, cat, snake, demon (black sclera), machine (aperture pupil), vampire (bloodshot, glowing rings), shadow (eyes in darkness), alucard (glowing slit-pupil eye in darkness; its preset fills the screen with a swarm of 24 small ones); small eyes can mix styles.

![demo](docs/demo.gif)

*Rendered offline with `tools/render_demo.py` (styles: human, vampire + mix, demon, machine, cat + reptile, shadow, alucard; 4 → 24 small eyes; GIF at 2× speed). Full 32 s clip: [docs/demo.mp4](docs/demo.mp4)*

> Живые обои: огромный красный глаз из ASCII-символов следит за курсором, моргает, расширяет зрачок, оглядывается и иногда глитчит. Отдельный глаз на каждом мониторе. Работает на Linux (Hyprland) и Windows 10/11.

### Styles

![styles](docs/styles.png)

### Settings window

![settings](docs/settings.png)

`eye-wallpaper --settings` — RU / EN interface, style, colour wheel for the eye and, separately, the iris (big / small / all eyes), number of small eyes, bar tiles. Changes apply live.

## Features

- 3D eyeball shaded on a grid of glyph cells (numpy): iris fibres, veins, lids, lashes, highlight
- follows the cursor across all monitors, with eased, saccade-like motion
- blinks (sometimes twice), pupil reacts to idle time and cursor speed
- 8 eye styles, separate colours for the eye and the iris, 0–24 small eyes with their own blinking and glances; they never overlap the big eye, which shrinks to make room
  > **Old or weak PC?** Keep the small eyes at 0–6. Each one costs CPU (the wallpaper renders on the CPU): on an i7-12650H laptop with two 1080p monitors it is ~35% of one core with none, ~57% with 12 and ~67% with 24, more while the cursor moves. The alucard preset turns on all 24.
- RGB-split and row-shift glitches, steady "ink" shimmer
- rendering is aligned to the display refresh; the heavy shading is cached while the eye is still

## Linux (Hyprland / wlroots)

Runs as a layer-shell surface under your windows. Cursor position comes from the Hyprland IPC socket, so the cursor tracking is Hyprland-specific.

Dependencies (Arch package names):

```sh
sudo pacman -S python-gobject gtk4 gtk4-layer-shell python-cairo python-numpy noto-fonts
```

Install — starts the eye now and on every login (adds autostart to `~/.config/hypr/hyprland.lua` if you use the Lua config, otherwise an `exec-once` block to `hyprland.conf`; links the launcher to `~/.local/bin`):

```sh
./install.sh              # remove: ./install.sh --uninstall
```

Manual control:

```sh
eye-wallpaper             # toggle
eye-wallpaper --start     # start if not running
eye-wallpaper --stop
eye-wallpaper --settings  # HUD window: on/off, colour wheel for big/small eyes, how many eyes, bar tiles
```

Settings live in `~/.config/eye-wallpaper/config.json`; the running wallpaper applies changes immediately. Bind it to a key, e.g. in `keybinds.lua`: `hl.bind(mainMod .. " + W", hl.dsp.exec_cmd("~/.local/bin/eye-wallpaper --settings"))`. The window's *ОБОИ…* button opens your wallpaper picker (`EYE_WALLPAPER_PICKER`, default hyprquickpaper).

Defaults for a fresh config (environment variables):

| Variable | Default | Meaning |
|---|---|---|
| `EYE_EXTRA` | `6` | number of smaller eyes around the big one (0–24) |
| `EYE_BAR` | `1` | `0` hides the two small manga-eye tiles in the top bar |
| `EYE_BAR_X` | `560` | left edge of the bar tiles, px from the monitor's left |
| `EYE_BAR_Y` | `3` | top margin of the bar tiles |

## Windows 10 / 11

The eye window is placed into the desktop's `WorkerW` layer, behind the desktop icons (the same technique Wallpaper Engine and Lively Wallpaper use).

> **Status: experimental.** The Windows front-end is tested only in `--window` mode; the behind-the-icons part has not been tried on real Windows yet. Issues and PRs are welcome.

1. Install [Python 3.10+](https://www.python.org/downloads/) (tick *Add python.exe to PATH*).
2. In this folder:
   ```bat
   pip install -r requirements-windows.txt
   ```
3. Double-click **`install_windows.bat`** — the eye starts now and on every login (a shortcut is put into the Startup folder). Remove: `install_windows.bat /u`.

Manual: **`run_windows.bat`** to start, **`stop_windows.bat`** to stop (your normal wallpaper comes back).

Debug in a normal window (works on any OS):

```bat
python eye_windows.py --window
```

## How it works

| File | What it does |
|---|---|
| `eye_core.py` | platform-independent: eye shading on a glyph-cell grid, styles, small eyes, blinking / pupil / saccade behaviour, gaze easing |
| `eye_config.py` | settings file `~/.config/eye-wallpaper/config.json` (shared by the wallpaper and the window) |
| `eye_settings.py` | GTK4 HUD settings window with a colour wheel |
| `eye_linux.py` | GTK4 + gtk4-layer-shell front-end, cairo glyph atlas, Hyprland cursor, optional bar tiles |
| `eye_windows.py` | pygame + Win32 (ctypes) front-end, WorkerW embedding, DPI-aware multi-monitor |
| `tools/render_demo.py` | renders a demo clip offline with ffmpeg |

Each frame the core returns a glyph index and an RGB colour per cell; the front-end expands them to pixels with a glyph atlas (coverage mask × per-cell colour).

## License

MIT
