"""Résolution d'un nom parlé vers une application (.desktop)."""
from __future__ import annotations

import os
from difflib import SequenceMatcher
from pathlib import Path

from .text import strip_accents


def _dirs() -> list[Path]:
    home = Path.home()
    xdg = [Path(p) for p in os.environ.get("XDG_DATA_DIRS", "/usr/local/share:/usr/share").split(":")]
    return [home / ".local/share/applications", *(d / "applications" for d in xdg),
            home / ".local/share/flatpak/exports/share/applications",
            Path("/var/lib/flatpak/exports/share/applications")]


def desktop_entries() -> dict[str, list[str]]:
    """id -> noms (Name, GenericName, localisés, et dernier segment de l'id)."""
    out: dict[str, list[str]] = {}
    for d in _dirs():
        for f in d.glob("*.desktop") if d.is_dir() else []:
            if f.stem in out:
                continue
            names, hidden, in_entry = [], False, False
            try:
                lines = f.read_text(errors="ignore").splitlines()
            except OSError:
                continue
            for line in lines:
                if line.startswith("["):
                    in_entry = line.strip() == "[Desktop Entry]"
                elif in_entry and "=" in line:
                    k, v = line.split("=", 1)
                    if k.startswith(("Name", "GenericName")):
                        names.append(v)
                    elif k in ("NoDisplay", "Hidden") and v.strip().lower() == "true":
                        hidden = True
            if not hidden:
                out[f.stem] = names + [f.stem.split(".")[-1]]
    return out


def display_name(app_id: str) -> str:
    """Nom à prononcer (« io.itch.itch » -> « itch ») : la ligne Name= du .desktop, sinon l'identifiant."""
    for d in _dirs():
        try:
            lines = (d / f"{app_id}.desktop").read_text(errors="ignore").splitlines()
        except OSError:
            continue
        in_entry = False
        for line in lines:
            if line.startswith("["):
                in_entry = line.strip() == "[Desktop Entry]"
            elif in_entry and line.startswith("Name="):
                return line[5:].strip() or app_id
    return app_id


def _norm(s: str) -> str:
    return strip_accents(s.lower()).strip()


def resolve_app(spoken: str, aliases: dict[str, str] | None = None, entries=None, min_score: float = 0.7) -> str | None:
    """min_score=0.9 : seulement un nom exact (ou un mot entier du nom), pas une simple ressemblance."""
    q = _norm(spoken)
    q = _norm((aliases or {}).get(q, q))
    best, best_s = None, 0.0
    for app_id, names in (entries if entries is not None else desktop_entries()).items():
        for name in names:
            n = _norm(name)
            if n == q:
                s = 1.0
            elif q in n.split() or n in q.split():
                s = 0.9
            elif n in q and len(q) - len(n) >= 2:
                s = 0.0   # « twitch » n'est pas « itch »
            else:
                s = SequenceMatcher(None, q, n).ratio()
            if s > best_s:
                best, best_s = app_id, s
    return best if best_s >= min_score else None
