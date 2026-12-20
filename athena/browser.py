"""Onglets Firefox : lecture du fichier de session (sessionstore-backups/recovery.jsonlz4).

Firefox n'a pas d'API externe pour lister ses onglets, mais il écrit ce fichier (LZ4 « mozLz40 »)
à chaque changement, au plus tous les ~15 s. Un onglet ouvert à l'instant peut donc manquer.
"""
from __future__ import annotations

import glob
import json
import os
from difflib import SequenceMatcher
from urllib.parse import urlparse

from .text import STOP, tokenize

MAGIC = b"mozLz40\0"
PROFILE_GLOBS = [
    "~/.config/mozilla/firefox/*/sessionstore-backups/recovery.jsonlz4",
    "~/.mozilla/firefox/*/sessionstore-backups/recovery.jsonlz4",
    "~/.var/app/org.mozilla.firefox/.mozilla/firefox/*/sessionstore-backups/recovery.jsonlz4",
    "~/.var/app/org.mozilla.firefox/config/mozilla/firefox/*/sessionstore-backups/recovery.jsonlz4",
]


def lz4_block_decompress(src: bytes, size: int) -> bytes:
    out = bytearray()
    i, n = 0, len(src)
    while i < n:
        token = src[i]
        i += 1
        lit = token >> 4
        if lit == 15:
            while True:
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        out += src[i:i + lit]
        i += lit
        if i >= n:
            break
        off = src[i] | (src[i + 1] << 8)
        i += 2
        ml = token & 15
        if ml == 15:
            while True:
                b = src[i]
                i += 1
                ml += b
                if b != 255:
                    break
        ml += 4
        start = len(out) - off
        if off >= ml:
            out += out[start:start + ml]
        else:  # copie chevauchante
            for k in range(ml):
                out.append(out[start + k])
    return bytes(out[:size] if size else out)


def read_jsonlz4(path: str) -> dict:
    raw = open(path, "rb").read()
    if raw[:8] != MAGIC:
        raise ValueError("pas un fichier mozLz40")
    size = int.from_bytes(raw[8:12], "little")
    try:  # lz4 est bien plus rapide s'il est installé
        import lz4.block
        data = lz4.block.decompress(raw[12:], uncompressed_size=size)
    except ImportError:
        data = lz4_block_decompress(raw[12:], size)
    return json.loads(data)


def session_file() -> str | None:
    files = [f for g in PROFILE_GLOBS for f in glob.glob(os.path.expanduser(g))]
    return max(files, key=os.path.getmtime) if files else None


def extract_tabs(session: dict) -> list[dict]:
    """[{title, url, pos (1-based dans sa fenêtre), window, selected}] pour toutes les fenêtres."""
    tabs = []
    for w, win in enumerate(session.get("windows", [])):
        for p, tab in enumerate(win.get("tabs", []), 1):
            entries = tab.get("entries") or []
            if not entries:
                continue
            e = entries[min(max(tab.get("index", len(entries)), 1), len(entries)) - 1]
            tabs.append({"title": e.get("title") or e.get("url", ""), "url": e.get("url", ""),
                         "pos": p, "window": w, "selected": p == win.get("selected")})
    return tabs


def open_tabs() -> list[dict]:
    f = session_file()
    return extract_tabs(read_jsonlz4(f)) if f else []


def _words(tab: dict) -> set[str]:
    host = urlparse(tab["url"]).netloc.replace("-", ".").split(".")
    return {t for t in tokenize(tab["title"])[1] + [h.lower() for h in host if h]}


def best_tab(spoken: str, tabs: list[dict]) -> tuple[dict | None, float]:
    """(meilleur onglet, score 0-1) : part des mots dits retrouvés dans le titre ou le nom de domaine."""
    q = [t for t in tokenize(spoken)[1] if t not in STOP]
    if not q:
        return None, 0.0
    best, best_key = None, (0.0, 0)
    for tab in tabs:
        words = _words(tab)
        hits = sum(1 for w in q if any(w == x or (len(w) >= 4 and SequenceMatcher(None, w, x).ratio() >= 0.8)
                                       for x in words))
        key = (hits / len(q), -len(words))  # à score égal : le titre le plus court (le plus précis)
        if key > best_key:
            best, best_key = tab, key
    return best, best_key[0]


def resolve_tab(spoken: str, tabs: list[dict] | None = None, min_score: float = 0.6) -> dict | None:
    """Onglet le mieux rapproché de ce qui a été dit (titre + nom de domaine), tolérant aux erreurs d'oreille."""
    tab, score = best_tab(spoken, open_tabs() if tabs is None else tabs)
    return tab if tab and score >= min_score else None
