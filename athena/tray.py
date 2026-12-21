"""Applications en arrière-plan : les icônes de la barre système (StatusNotifierItem, sur D-Bus).

On les rouvre et on les quitte par les entrées de LEUR menu (« Open », « Quitter »…), comme à la souris :
aucun processus n'est tué. Un processus sans icône n'est pas vu.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from difflib import SequenceMatcher

from .text import strip_accents
from .windows import expand_targets

WATCHER = "org.kde.StatusNotifierWatcher"
_OPEN = re.compile(r"(open|show|restore|ouvrir|afficher|restaurer)\b")
_QUIT = re.compile(r"(quit|quitter|exit)\b")
_IGNORED = {"xdg-dbus-proxy", "python", "python3", "electron", "org", "com", "status", "icon"}


def _bus(*args: str):
    """Appel busctl (session) -> « data » du JSON, ou None."""
    try:
        r = subprocess.run(["busctl", "--user", "--json=short", *args], capture_output=True, text=True, timeout=3)
        return json.loads(r.stdout or "{}") if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError, ValueError):
        return None


def _prop(service: str, path: str, name: str) -> str:
    d = _bus("get-property", service, path, "org.kde.StatusNotifierItem", name)
    return str((d or {}).get("data", ""))


def _process(service: str) -> str:
    d = _bus("call", "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
             "GetConnectionUnixProcessID", "s", service)
    try:
        with open(f"/proc/{d['data'][0]}/comm") as f:
            return f.read().strip()
    except (OSError, TypeError, KeyError, IndexError):
        return ""


def make_item(service: str, path: str, ident: str, title: str, menu: str, process: str = "") -> dict:
    base = re.sub(r"_status_icon_\d+$", "", ident)
    words = {w for s in (base, title, process) for w in (s.lower(), *re.split(r"[\s._-]+", s.lower()))}
    return {"service": service, "path": path, "menu": menu, "name": title or base or process,
            "names": sorted(w for w in words if len(w) > 1 and w not in _IGNORED)}


def items() -> list[dict]:
    if not shutil.which("busctl"):
        return []
    d = _bus("get-property", WATCHER, "/StatusNotifierWatcher", WATCHER, "RegisteredStatusNotifierItems")
    out = []
    for entry in (d or {}).get("data", []):
        service, slash, rest = str(entry).partition("/")
        path = slash + rest if slash else "/StatusNotifierItem"
        ident, title, menu = (_prop(service, path, n) for n in ("Id", "Title", "Menu"))
        if ident or title:
            out.append(make_item(service, path, ident, title, menu, _process(service)))
    return out


def find(spoken: str, found: list[dict], cfg: dict) -> dict | None:
    """L'application en arrière-plan désignée. Seuil élevé : on peut la quitter ensuite."""
    norm = lambda x: strip_accents(str(x).lower()).strip()
    alias = (cfg.get("app_aliases") or {}).get(norm(spoken), spoken)
    targets = [norm(t) for t in expand_targets(str(alias).removesuffix(".desktop"), cfg)]
    best, best_s = None, 0.85
    for item in found:
        score = max((SequenceMatcher(None, t, norm(n)).ratio() for t in targets for n in item["names"]), default=0.0)
        if score >= best_s and (best is None or score > best_s):
            best, best_s = item, score
    return best


def menu_entries(item: dict) -> list[tuple[int, str]]:
    """[(id, libellé)] des entrées actives du premier niveau du menu."""
    if not item.get("menu"):
        return []
    d = _bus("call", item["service"], item["menu"], "com.canonical.dbusmenu", "GetLayout", "iias", "--",
             "0", "1", "0")
    out = []
    try:
        for child in d["data"][1][2]:
            ident, props, _ = child["data"]
            get = lambda k, default: props.get(k, {}).get("data", default)
            if get("enabled", True) and get("visible", True) and get("label", ""):
                out.append((ident, str(get("label", "")).replace("_", "")))
    except (TypeError, KeyError, IndexError, ValueError):
        return []
    return out


def _click(item: dict, pattern: re.Pattern, dry: bool) -> bool:
    for ident, label in menu_entries(item):
        if pattern.match(strip_accents(label.lower())):
            if dry:
                print(f"  [dry-run] menu de {item['name']} : « {label} »")
                return True
            return _bus("call", item["service"], item["menu"], "com.canonical.dbusmenu", "Event", "isvu", "--",
                        str(ident), "clicked", "s", "", "0") is not None
    return False


def show(item: dict, dry: bool = False) -> bool:
    """Affiche la fenêtre : entrée « Open / Ouvrir » du menu, sinon le clic sur l'icône (Activate)."""
    if _click(item, _OPEN, dry):
        return True
    if dry:
        print(f"  [dry-run] activation de {item['name']}")
        return True
    return _bus("call", item["service"], item["path"], "org.kde.StatusNotifierItem", "Activate", "ii", "0", "0") is not None


def quit_app(item: dict, dry: bool = False) -> bool:
    return _click(item, _QUIT, dry)
