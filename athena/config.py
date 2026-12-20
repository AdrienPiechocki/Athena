"""Configuration (~/.config/athena/config.yaml) fusionnée avec les valeurs par défaut."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

DEFAULTS: dict = {
    "languages": ["fr", "en"],          # langues écoutées en parallèle
    "wakewords": ["athena", "athéna", "atena", "athina"],
    "wake_similarity": 0.8,             # tolérance aux erreurs de la reconnaissance
    "threshold": 0.6,                   # score minimal pour exécuter une commande
    "armed_seconds": 6,                 # fenêtre d'écoute après "Athena" seul
    "confirm_seconds": 8,
    "feedback": "speak",                # speak | none
    "models": {},                       # {"fr": "/chemin/modele", "en": "..."}
    "app_aliases": {},                  # mot dit -> nom d'application, ex: {musique: spotify}
    # nom dit -> app_id possibles de la fenêtre (comparaison floue : "discorde" ~ "discord")
    "window_aliases": {
        "discord": ["discord", "vesktop", "legcord"],
        "navigateur": ["firefox"], "browser": ["firefox"],
        "terminal": ["konsole", "kitty", "alacritty", "foot"],
        "fichiers": ["dolphin", "nautilus", "thunar"], "files": ["dolphin", "nautilus", "thunar"],
    },
    "contacts": {},                     # prononcé -> écrit, ex: {"kaybee": "xk_gamer42"}
    "window_focus_cmd": None,           # ex: ["mon-script-focus", "{app}"] (sinon détection auto)
    "terminal": None,                   # ex: "kitty" ; sinon détection automatique
}


def config_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "athena"


def data_dir() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local/share")) / "athena"


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for k, v in over.items():
        out[k] = _merge(out[k], v) if isinstance(v, dict) and isinstance(out.get(k), dict) else v
    return out


def load_config(path: Path | None = None) -> dict:
    path = path or config_dir() / "config.yaml"
    if path.exists():
        return _merge(DEFAULTS, yaml.safe_load(path.read_text()) or {})
    return dict(DEFAULTS)
