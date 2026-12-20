"""Recherche de fichiers par nom (tolérante aux erreurs de transcription) + mémoire des derniers résultats."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

from .text import STOP, similar, strip_accents, tokenize

SKIP_DIRS = {"node_modules", "__pycache__", "site-packages", "venv", "target", "proc", "sys"}
RECENT_SECONDS = 600
LAST: dict = {"results": [], "time": 0.0}  # résultats de la dernière recherche, pour « ouvre le deuxième »


def _name_tokens(name: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", strip_accents(name.lower()))


def _match(query: list[str], name_tokens: list[str]) -> tuple[int, int] | None:
    """(tokens exacts, tokens approchés) si TOUS les mots de la requête sont trouvés, sinon None."""
    exact = fuzzy = 0
    for q in query:
        if any(q == t or (len(q) >= 3 and q in t) for t in name_tokens):
            exact += 1
        elif len(q) >= 4 and any(similar(q, t) >= 0.84 for t in name_tokens):
            fuzzy += 1
        else:
            return None
    return exact, fuzzy


def search(query: str, roots: list[str], limit: int = 8, budget: float = 4.0) -> list[Path]:
    """Fichiers et dossiers dont le nom contient tous les mots de la requête.

    Classement : correspondances exactes d'abord, puis les plus récemment modifiés.
    Les dossiers cachés (.cache, .git…) sont ignorés ; la recherche s'arrête après `budget` secondes.
    """
    q = [t for t in tokenize(query)[1] if t not in STOP]
    if not q:
        return []
    end = time.monotonic() + budget
    hits: list[tuple[tuple[int, int], Path]] = []
    stack = [os.path.expanduser(r) for r in roots]
    while stack and time.monotonic() < end:
        d = stack.pop()
        try:
            with os.scandir(d) as it:
                for e in it:
                    if e.name.startswith("."):
                        continue
                    is_dir = e.is_dir(follow_symlinks=False)
                    m = _match(q, _name_tokens(e.name))
                    if m:
                        hits.append((m, Path(e.path)))
                    if is_dir and e.name not in SKIP_DIRS:
                        stack.append(e.path)
        except OSError:
            continue

    def key(h):
        (exact, fuzzy), p = h
        try:
            mtime = p.stat().st_mtime
        except OSError:
            mtime = 0
        return (-exact, fuzzy, -mtime, len(p.parts))

    return [p for _, p in sorted(hits, key=key)[:limit]]


def remember(results: list[Path]) -> None:
    LAST["results"], LAST["time"] = list(results), time.monotonic()


def recall(n: int) -> Path | None:
    """n-ième résultat (à partir de 1) de la dernière recherche, si elle est assez récente."""
    if time.monotonic() - LAST["time"] > RECENT_SECONDS or not 1 <= n <= len(LAST["results"]):
        return None
    return LAST["results"][n - 1]


def has_recent() -> bool:
    return bool(LAST["results"]) and time.monotonic() - LAST["time"] <= RECENT_SECONDS


def content_search(query: str, roots: list[str], limit: int = 8, timeout: float = 8.0) -> list[tuple[Path, int, str]]:
    """Fichiers texte dont le CONTENU contient la phrase (ripgrep : sans casse, 1re ligne trouvée par fichier).

    Respecte .gitignore, ignore fichiers cachés/binaires/> 2 Mo. Renvoie [(chemin, n° de ligne, extrait)],
    les plus récemment modifiés d'abord. Lève FileNotFoundError si ripgrep n'est pas installé.
    """
    rg = shutil.which("rg")
    if not rg:
        raise FileNotFoundError("rg")
    query = query.strip()
    if not query:
        return []
    argv = [rg, "-F", "-i", "-n", "-m", "1", "--null", "--no-heading", "--with-filename",
            "--max-filesize", "2M", "--max-columns", "160", "--max-columns-preview", "--", query,
            *[os.path.expanduser(r) for r in roots]]
    try:
        out = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=timeout).stdout
    except subprocess.TimeoutExpired as e:  # résultats partiels
        out = (e.stdout.decode(errors="replace") if isinstance(e.stdout, bytes) else e.stdout) or ""
    hits = []
    for line in out.splitlines()[:300]:
        path, sep, rest = line.partition("\0")
        num, _, text = rest.partition(":")
        if sep and num.isdigit():
            hits.append((Path(path), int(num), text.strip()))

    def mtime(h):
        try:
            return h[0].stat().st_mtime
        except OSError:
            return 0

    return sorted(hits, key=mtime, reverse=True)[:limit]
