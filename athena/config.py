"""Configuration (~/.config/athena/config.yaml) fusionnée avec les valeurs par défaut."""
from __future__ import annotations

import os
from pathlib import Path

import yaml

from .browser import ALL_IDS

DEFAULTS: dict = {
    "languages": ["fr", "en"],          # langues écoutées en parallèle
    "wakewords": ["athena", "athéna", "atena", "athina"],
    "wake_similarity": 0.8,             # tolérance aux erreurs de la reconnaissance
    "threshold": 0.6,                   # score minimal pour exécuter une commande
    "armed_seconds": 6,                 # fenêtre d'écoute après "Athena" seul
    "confirm_seconds": 8,
    "followup_seconds": 60,             # après une action sur un fichier : « maintenant, ouvre-le » sans « Athena »
    "feedback": "speak",                # speak | none
    "models": {},                       # {"fr": "/chemin/modele", "en": "..."}
    "word_aliases": {},                  # mot mal entendu -> mot voulu, ex: {mais: mets} (voir `athena alias`)
    "app_aliases": {},                  # mot dit -> nom d'application, ex: {musique: spotify}
    # nom dit -> app_id possibles de la fenêtre (comparaison floue : "discorde" ~ "discord")
    "window_aliases": {
        "discord": ["discord", "vesktop", "legcord"],
        "navigateur": list(ALL_IDS), "browser": list(ALL_IDS),
        "terminal": ["konsole", "kitty", "alacritty", "foot"], "console": ["konsole"],
        "fichiers": ["dolphin", "nautilus", "thunar"], "files": ["dolphin", "nautilus", "thunar"],
        "delphine": ["dolphin"], "dauphin": ["dolphin"], "dolphine": ["dolphin"],   # transcriptions de « Dolphin »
        "explorateur": ["dolphin", "nautilus", "thunar", "nemo", "pcmanfm"],
        "explorateur de fichiers": ["dolphin", "nautilus", "thunar", "nemo", "pcmanfm"],
        "gestionnaire de fichiers": ["dolphin", "nautilus", "thunar", "nemo", "pcmanfm"],
        "file explorer": ["dolphin", "nautilus", "thunar", "nemo", "pcmanfm"],
        "file manager": ["dolphin", "nautilus", "thunar", "nemo", "pcmanfm"],
    },
    "audio_ignore": [],                 # applications que « le volume de la vidéo » ne touche pas
    "browsers": [],                     # app_id d'autres navigateurs non reconnus, ex: [midori]
    "search_roots": ["~"],              # où chercher les fichiers
    "search_timeout": 4.0,              # secondes max pour une recherche de fichiers
    "search_engines": {                 # {q} = recherche ; "default" sert à « cherche … »
        "default": "https://duckduckgo.com/?q={q}",
        "youtube": "https://www.youtube.com/results?search_query={q}",
        "wikipedia": "https://fr.wikipedia.org/w/index.php?search={q}",
        "maps": "https://www.openstreetmap.org/search?query={q}",
    },
    "contacts": {},                     # prononcé -> écrit, ex: {"kaybee": "xk_gamer42"}
    "desktop": "auto",                  # auto | sway | hyprland | kde | gnome | x11
    "tab_switch_timeout": 1.5,          # secondes d'attente que le titre du navigateur suive après un changement d'onglet
    "keyboard_layout": "",              # fr, us, de… (vide = détection automatique de la session)
    "type_via_clipboard": False,        # taper via wl-copy + Ctrl+V (si ydotool tape en QWERTY sur AZERTY)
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


def aliases_path() -> Path:
    return config_dir() / "aliases.yaml"


def read_aliases(path: Path | None = None) -> dict[str, str]:
    path = path or aliases_path()
    data = yaml.safe_load(path.read_text()) if path.exists() else None
    return {str(k): str(v) for k, v in (data or {}).items()}


def write_aliases(aliases: dict[str, str], path: Path | None = None) -> Path:
    path = path or aliases_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    head = "# mot mal entendu par la reconnaissance: mot voulu   (géré par `athena alias`)\n"
    path.write_text(head + yaml.safe_dump(dict(sorted(aliases.items())), allow_unicode=True) if aliases else head)
    return path


# les tables « nom dit → valeur » de l'interface, onglet Contacts sauf `tab` (une extension peut en ajouter)
BOOKS: dict[str, dict] = {
    "contacts": {"title": "Contacts Discord", "left": "Nom dit", "right": "Pseudo tapé dans Discord",
                 "help": "Le nom tel qu'Athena l'entend (ligne « entendu : » du journal), puis le pseudo exact."},
    "app_aliases": {"tab": "vocab", "title": "Surnoms d'applications", "left": "Nom dit", "right": "Application",
                    "help": "Quand « ouvre … » ne trouve pas l'application : ce qu'Athena entend, puis son nom."},
}


def people_path() -> Path:
    return config_dir() / "contacts.yaml"


def read_people(path: Path | None = None) -> dict[str, dict[str, str]]:
    """Les tables enregistrées par `athena ui` ; chacune REMPLACE celle de config.yaml."""
    path = path or people_path()
    try:
        data = (yaml.safe_load(path.read_text()) if path.exists() else None) or {}
        return {book: {str(k): str(v) for k, v in (data[book] or {}).items()} for book in BOOKS if book in data}
    except (OSError, yaml.YAMLError, AttributeError, TypeError) as e:
        print(f"  ! {path} illisible : {e}")
        return {}


def load_config(path: Path | None = None) -> dict:
    from . import extensions
    from .text import set_word_aliases
    extensions.load()   # elles ajoutent des réglages par défaut
    cpath = path or config_dir() / "config.yaml"
    cfg = _merge(DEFAULTS, yaml.safe_load(cpath.read_text()) or {}) if cpath.exists() else dict(DEFAULTS)
    cfg["word_aliases"] = {**(cfg.get("word_aliases") or {}), **read_aliases(None if path is None else path.with_name("aliases.yaml"))}
    cfg.update(read_people(None if path is None else path.with_name("contacts.yaml")))
    set_word_aliases(cfg["word_aliases"])
    return cfg
