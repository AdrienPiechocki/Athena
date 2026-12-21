"""Mémoire des fichiers manipulés : « maintenant, ouvre-le », « supprime-le », « open it ».

Conservée dans ~/.local/share/athena/memory.json (les 20 derniers chemins, rien d'autre).
"""
from __future__ import annotations

import json
from pathlib import Path

from .config import data_dir
from .text import tokenize

KEPT = 20
REF = "cela"   # « ouvre-le » est réécrit « ouvre cela » : « le » seul est un mot vide, invisible à la recherche
REF_WORDS = {"cela", "ca", "it", "that", "this", "fichier", "file", "ce", "cet", "dernier", "last"}
VERBS = {"ouvre", "ouvrir", "open", "lis", "lit", "lire", "read", "copie", "copier", "copy", "duplique", "deplace",
         "deplacer", "transfere", "move", "renomme", "renommer", "rename", "supprime", "supprimer", "delete",
         "jette", "trash", "mets"}
PRONOUNS = {"le", "la", "les", "ca", "it", "that"}
# ce qui peut suivre un pronom ; devant tout autre mot, « le » est un article (« ouvre le terminal »)
AFTER = {"vers", "dans", "sur", "a", "en", "to", "into", "in", "as", "et", "and", "puis", "ensuite", "then",
         "maintenant", "now", "stp", "svp", "s", "please"}


_simulated: list[str] | None = None   # --dry-run : mémoire en RAM, où les fichiers « créés » n'existent pas


def simulate(on: bool) -> None:
    global _simulated
    _simulated = None
    if on:
        _simulated = _load()


def exists(p: Path) -> bool:
    return _simulated is not None or p.exists()


def path() -> Path:
    return data_dir() / "memory.json"


def _load() -> list[str]:
    if _simulated is not None:
        return list(_simulated)
    try:
        data = json.loads(path().read_text())
    except (OSError, ValueError):
        return []
    return [p for p in data if isinstance(p, str)] if isinstance(data, list) else []


def _save(items: list[str]) -> None:
    global _simulated
    if _simulated is not None:
        _simulated = items[-KEPT:]
        return
    try:
        path().parent.mkdir(parents=True, exist_ok=True)
        path().write_text(json.dumps(items[-KEPT:], ensure_ascii=False))
    except OSError as e:
        print(f"  ! mémoire non enregistrée : {e}")


def remember(p: Path) -> None:
    _save([x for x in _load() if x != str(p)] + [str(p)])


def forget(p: Path) -> None:
    _save([x for x in _load() if x != str(p)])


def last() -> Path | None:
    items = _load()
    return Path(items[-1]) if items else None


def recent() -> list[Path]:
    """Du plus récent au plus ancien."""
    return [Path(p) for p in reversed(_load())]


def is_reference(words: list[str]) -> bool:
    """« cela », « ce fichier » : la mémoire, pas un nom à chercher."""
    norm = tokenize(" ".join(words))[1]
    return bool(norm) and set(norm) <= REF_WORDS and set(norm) != {"fichier"} and set(norm) != {"file"}


def refer(text: str) -> str:
    """Remplace le pronom d'un ordre sur un fichier par `cela` ; sinon renvoie le texte tel quel."""
    raw, norm = tokenize(text)
    out, changed, i = list(raw), False, 0
    while i < len(norm):
        following = norm[i + 2] if i + 2 < len(norm) else None
        if norm[i] == "l" and i + 1 < len(norm) and norm[i + 1] in VERBS:   # « tu peux l'ouvrir »
            out[i], out[i + 1] = raw[i + 1], REF
            changed, i = True, i + 2
            continue
        if norm[i] in VERBS and i + 1 < len(norm) and norm[i + 1] in PRONOUNS \
                and (following is None or following in AFTER) \
                and (norm[i] != "mets" or "corbeille" in norm) \
                and not (norm[i] in ("copie", "copy") and norm[i + 1] in ("ca", "cela", "this", "that")
                         and following not in ("dans", "vers", "sur", "to", "into")):   # « copie ça » : la sélection
            out[i + 1] = REF
            changed, i = True, i + 2
            continue
        i += 1
    return " ".join(out) if changed else text
