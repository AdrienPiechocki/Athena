"""Marque-pages des navigateurs, en LECTURE SEULE et sans rien envoyer nulle part.

Gecko : `places.sqlite` (verrouillé par le navigateur ouvert : on lit une copie). Chromium : `Bookmarks` (JSON).
Les autres navigateurs (Epiphany, Falkon, qutebrowser) ne sont pas lus.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
from pathlib import Path

from . import browser

SCHEMES = ("http://", "https://", "file://", "ftp://")   # jamais javascript:, data:, place:…
_SQL = """SELECT COALESCE(NULLIF(b.title, ''), p.url), p.url FROM moz_bookmarks b
          JOIN moz_places p ON p.id = b.fk WHERE b.type = 1 ORDER BY b.dateAdded"""


def read_places(path: str) -> list[dict]:
    with tempfile.TemporaryDirectory() as tmp:   # dossier privé, effacé aussitôt (la base contient l'historique)
        copy = Path(tmp) / "places.sqlite"
        shutil.copyfile(path, copy)
        if Path(path + "-wal").exists():          # les ajouts récents sont encore dans le journal
            shutil.copyfile(path + "-wal", f"{copy}-wal")
        db = sqlite3.connect(copy)
        try:
            rows = db.execute(_SQL).fetchall()
        finally:
            db.close()
    return [{"title": t, "url": u} for t, u in rows]


def read_chromium(path: str) -> list[dict]:
    out: list[dict] = []

    def walk(node: dict) -> None:
        if node.get("type") == "url":
            out.append({"title": node.get("name") or node.get("url", ""), "url": node.get("url", "")})
        for child in node.get("children") or []:
            walk(child)

    for root in json.loads(Path(path).read_text(encoding="utf-8")).get("roots", {}).values():
        if isinstance(root, dict):
            walk(root)
    return out


def _read(key: str) -> list[dict]:
    b = browser.get(key)
    if b.engine == "gecko":
        path, reader = browser._newest(b.roots, ("*/places.sqlite",)), read_places
    elif b.engine == "chromium":
        path, reader = browser._newest(b.roots, ("*/Bookmarks", "Bookmarks")), read_chromium
    else:
        return []
    if not path:
        return []
    try:
        return reader(path)
    except (OSError, ValueError, sqlite3.Error) as e:
        print(f"  ! marque-pages {b.name} illisibles : {e}")
        return []


def load(key: str = "") -> list[dict]:
    """Marque-pages du navigateur `key`, ou de tous (le navigateur par défaut d'abord), sans doublon d'adresse."""
    if key:
        keys = [key]
    else:
        default = browser.default_key()
        keys = sorted(browser.BROWSERS, key=lambda k: k != default)
    seen: dict[str, dict] = {}
    for k in keys:
        for m in _read(k):
            if m["url"].lower().startswith(SCHEMES):
                seen.setdefault(m["url"], {**m, "browser": k})
    return list(seen.values())


def search(spoken: str, marks: list[dict], limit: int = 8, min_score: float = 0.6) -> list[dict]:
    """Les marque-pages qui correspondent le mieux (titre + nom de domaine), meilleurs d'abord."""
    scored = []
    for m in marks:
        score = browser.best_tab(spoken, [m])[1]
        if score >= min_score:
            scored.append((-score, len(m["title"]), len(m["url"]), m))
    return [x[-1] for x in sorted(scored, key=lambda x: x[:3])[:limit]]
