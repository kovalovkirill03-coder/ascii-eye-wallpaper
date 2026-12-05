"""Settings shared by the wallpaper and the settings window (JSON file)."""
import json
import os

PATH = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.expanduser("~/.config")),
                    "eye-wallpaper", "config.json")

DEFAULTS = {
    "enabled": True,                 # start on login (launcher --start respects it)
    "color": "#cd162a",              # big eye accent
    "small_color": "#cd162a",        # small eyes accent
    "iris": "",                      # big eye iris colour, "" = same as "color"
    "small_iris": "",                # small eyes iris colour, "" = same as "small_color"
    "lang": "ru",                    # settings window language: "ru" or "en"
    "style": "human",                # big eye style (eye_core.STYLES)
    "small_style": "human",          # small eyes: a style or "mix"
    "extra": int(os.environ.get("EYE_EXTRA", 6)),
    "bar": os.environ.get("EYE_BAR", "1") != "0",
}

PRESETS = [                          # name, hex
    ("Багровый", "#cd162a"), ("Алый", "#ff3b30"), ("Оранжевый", "#ff7a00"),
    ("Золотой", "#e0b020"), ("Ядовитый", "#39ff14"), ("Бирюзовый", "#00d4c0"),
    ("Синий", "#2a6bff"), ("Фиолетовый", "#9b30ff"), ("Розовый", "#ff2d95"),
    ("Белый", "#d8d8d8"),
]


STYLE_IDS = ["human", "cat", "reptile", "demon", "machine", "vampire", "shadow", "mix", "alucard"]

# "alucard" is a preset: its eye on the big one, a swarm of them around, blood red
ALUCARD = {"style": "alucard", "small_style": "alucard", "color": "#96000c",
           "small_color": "#96000c", "iris": "#ff141e", "small_iris": "#ff141e", "extra": 24}

TEXT = {                             # settings window strings
    "ru": {
        "title": "Глаза — настройки", "on": "ВКЛ", "style": "СТИЛЬ", "bright": "ЯРК",
        "for": "ЦВЕТ И СТИЛЬ ДЛЯ", "big": "БОЛЬШОЙ", "small": "МАЛЫЕ", "all": "ВСЕ",
        "eye": "ГЛАЗ", "iris": "РАДУЖКА", "same": "Радужка того же цвета, что и глаз",
        "count": "МАЛЫХ ГЛАЗ", "count_tip": "Каждый глаз нагружает процессор. На старых или слабых ПК лучше 0–6, не все 24.", "bar": "ГЛАЗА В ПАНЕЛИ", "wall": "ОБОИ…", "reset": "СБРОС",
        "styles": ["ЧЕЛОВЕК", "КОШКА", "ЗМЕЯ", "ДЕМОН", "МЕХА", "ВАМПИР", "ТЕНЬ", "МИКС", "АЛУКАРД"],
    },
    "en": {
        "title": "Eyes — settings", "on": "ON", "style": "STYLE", "bright": "BRT",
        "for": "COLOUR & STYLE FOR", "big": "BIG", "small": "SMALL", "all": "ALL",
        "eye": "EYE", "iris": "IRIS", "same": "Iris the same colour as the eye",
        "count": "SMALL EYES", "count_tip": "Each eye costs CPU. On old or weak PCs keep it at 0–6, not all 24.", "bar": "EYES IN THE BAR", "wall": "WALLPAPER…", "reset": "RESET",
        "styles": ["HUMAN", "CAT", "SNAKE", "DEMON", "MACHINE", "VAMPIRE", "SHADOW", "MIX", "ALUCARD"],
    },
}


def load():
    cfg = dict(DEFAULTS)
    try:
        with open(PATH) as f:
            cfg.update({k: v for k, v in json.load(f).items() if k in DEFAULTS})
    except (OSError, ValueError):
        pass
    cfg["extra"] = max(0, min(24, int(cfg["extra"])))
    return cfg


def save(cfg):
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cfg, f, indent=2, ensure_ascii=False)
    os.replace(tmp, PATH)


def mtime():
    try:
        return os.path.getmtime(PATH)
    except OSError:
        return 0.0


def hex_rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
