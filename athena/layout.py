"""Disposition du clavier de la session (fr, us, de…).

`ydotool` envoie des codes de touches PHYSIQUES (position QWERTY) : sur un clavier AZERTY, « a » sort « q » et
Ctrl+W devient Ctrl+Z. Il faut donc connaître la disposition pour (1) viser la bonne touche physique dans un
raccourci, (2) ne jamais taper de texte à l'aveugle.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from functools import lru_cache

# lettre voulue -> touche physique (nom QWERTY) qui la produit dans cette disposition
SWAPS = {
    "fr": {"a": "q", "q": "a", "z": "w", "w": "z", "m": ";"},
    "be": {"a": "q", "q": "a", "z": "w", "w": "z", "m": ";"},
    "de": {"y": "z", "z": "y"},
    "ch": {"y": "z", "z": "y"},
    "cz": {"y": "z", "z": "y"},
}

# signe voulu -> disposition -> (avec Maj, touche physique) ; disposition absente : on n'envoie rien plutôt qu'un autre signe
_AZERTY = {"apostrophe": (False, "4"), "slash": (True, ".")}
PUNCTUATION = {
    "apostrophe": {"us": (False, "apostrophe"), "fr": _AZERTY["apostrophe"], "be": _AZERTY["apostrophe"]},
    "slash": {"us": (False, "slash"), "fr": _AZERTY["slash"], "be": _AZERTY["slash"]},
}


def _out(argv: list[str]) -> str:
    if not shutil.which(argv[0]):
        return ""
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=3)
    except (OSError, subprocess.SubprocessError):
        return ""
    return r.stdout if r.returncode == 0 else ""


def _code(name: str) -> str:
    """'fr', 'fr(oss)', 'French', 'Français' -> 'fr'."""
    n = re.split(r"[(\s:+-]", name.strip().lower())[0]
    return {"french": "fr", "francais": "fr", "français": "fr", "german": "de", "deutsch": "de", "english": "us",
            "belgian": "be", "swiss": "ch"}.get(n, n)


@lru_cache(maxsize=1)
def detect_session() -> str:
    """Disposition active de la session, '' si inconnue."""
    kde = _out(["busctl", "--user", "call", "org.kde.keyboard", "/Layouts", "org.kde.KeyboardLayouts", "getLayout"])
    lst = _out(["busctl", "--user", "call", "org.kde.keyboard", "/Layouts", "org.kde.KeyboardLayouts", "getLayoutsList"])
    if kde and lst:
        idx = re.search(r"u (\d+)", kde)
        names = re.findall(r'\("([^"]*)"', lst)
        if idx and int(idx.group(1)) < len(names):
            return _code(names[int(idx.group(1))])
    gn = _out(["gsettings", "get", "org.gnome.desktop.input-sources", "mru-sources"]) or \
        _out(["gsettings", "get", "org.gnome.desktop.input-sources", "sources"])
    m = re.search(r"'xkb',\s*'([^']+)'", gn)
    if m:
        return _code(m.group(1))
    if os.environ.get("SWAYSOCK"):
        try:
            for i in json.loads(_out(["swaymsg", "-t", "get_inputs", "-r"]) or "[]"):
                if i.get("type") == "keyboard" and i.get("xkb_active_layout_name"):
                    return _code(i["xkb_active_layout_name"])
        except ValueError:
            pass
    if os.environ.get("HYPRLAND_INSTANCE_SIGNATURE"):
        m = re.search(r'"layout"\s*:\s*"([^",]+)', _out(["hyprctl", "getoption", "input:kb_layout", "-j"]))
        if m:
            return _code(m.group(1))
    if os.environ.get("XDG_SESSION_TYPE", "").lower() != "wayland":
        m = re.search(r"layout:\s*(\S+)", _out(["setxkbmap", "-query"]))
        if m:
            return _code(m.group(1))
    return _code(os.environ.get("XKB_DEFAULT_LAYOUT", ""))


def current(cfg: dict | None = None) -> str:
    """`keyboard_layout` de la configuration, sinon détection."""
    return _code(str((cfg or {}).get("keyboard_layout") or "")) or detect_session()


def physical_key(key: str, cfg: dict | None = None) -> str:
    """Touche physique (nom QWERTY) à presser pour obtenir `key` dans la disposition courante."""
    return SWAPS.get(current(cfg), {}).get(key, key)


def punctuation(key: str, cfg: dict | None = None) -> tuple[bool, str]:
    """(avec Maj, touche physique) d'un signe de `PUNCTUATION` ; (faux, "") si la disposition n'est pas connue."""
    return PUNCTUATION[key].get(current(cfg), (False, ""))
