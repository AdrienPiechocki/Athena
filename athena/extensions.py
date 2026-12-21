"""Extensions personnelles : du Python dans ~/.config/athena/extensions/<nom>/, chargé au démarrage.

    extension.py   ajoute ses accroches (voir ci-dessous) ; facultatif
    module.yaml    ses commandes, au format des modules livrés (athena/data/modules/), et ses types de contacts :

        contacts:
          clients: {title: Clients, left: Nom dit, right: Référence, help: "..."}

Un type de contacts apparaît dans l'onglet Contacts de `athena config` ; une commande s'en sert avec une variable
`{type: text, map: clients, known_only: true}`, ou en choisissant « Contact » dans l'interface.

Accroches : executor.BEFORE (prendre en charge une commande), executor.MSG / TAKES_TEXT / VIEWERS, desktop.BACKENDS
(fenêtres, saisie, clics), situation.SITES / NAMES, engine.HEARD / DICTATED / ACCEPT / REWRITES / SELECTION_BOOKS / NAMES,
config.DEFAULTS / BOOKS. Une extension est du code exécuté avec vos droits : n'y mettez que le vôtre.
"""
from __future__ import annotations

import importlib.util
import os
import re
import sys
from pathlib import Path

import yaml

LOADED: dict[str, Path] = {}   # nom -> dossier


def directory() -> Path:
    from .config import config_dir
    return Path(os.environ.get("ATHENA_EXTENSIONS") or config_dir() / "extensions")


def _contact_types(folder: Path) -> None:
    """La section `contacts:` de module.yaml : de nouvelles tables « nom dit → valeur »."""
    path = folder / "module.yaml"
    if not path.is_file():
        return
    from . import config
    for key, spec in ((yaml.safe_load(path.read_text()) or {}).get("contacts") or {}).items():
        if not re.fullmatch(r"[a-z][a-z0-9_]*", str(key)) or (key in config.DEFAULTS and key not in config.BOOKS):
            print(f"  ! extension {folder.name} : type de contacts « {key} » refusé (nom réservé ou incorrect)")
            continue
        spec = spec or {}
        config.DEFAULTS.setdefault(key, {})
        config.BOOKS.setdefault(key, {"title": str(spec.get("title") or key), "left": str(spec.get("left") or "Nom dit"),
                                      "right": str(spec.get("right") or "Valeur"), "help": str(spec.get("help") or "")})


def load() -> dict[str, Path]:
    """Charge une seule fois chaque extension ; une extension en panne n'empêche pas Athena de démarrer."""
    root = directory()
    found = {p.parent for pattern in ("*/extension.py", "*/module.yaml") for p in root.glob(pattern)} if root.is_dir() else []
    for folder in sorted(found):
        name, path = folder.name, folder / "extension.py"
        if name in LOADED:
            continue
        module = f"athena_ext_{name.replace('-', '_')}"
        try:
            if path.is_file():
                spec = importlib.util.spec_from_file_location(module, path)
                loaded = importlib.util.module_from_spec(spec)
                sys.modules[module] = loaded
                spec.loader.exec_module(loaded)
            _contact_types(folder)
            LOADED[name] = folder
        except Exception as e:   # code libre : n'importe quelle erreur est possible
            sys.modules.pop(module, None)
            print(f"  ! extension {name} ignorée : {type(e).__name__}: {e}")
    return LOADED
