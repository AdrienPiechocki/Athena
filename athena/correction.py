"""Corriger la demande précédente : « je voulais dire la vidéo, pas le dossier », « non, je parlais de Firefox ».

On garde le verbe et le reste de la demande, et on remplace ce qui a été mal compris.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from .text import STOP, tokenize

MARKERS = [m.split() for m in (
    "non je voulais dire", "non je parlais de", "je voulais dire", "je voulais parler de", "je parlais de",
    "je voulais parler du", "je parlais du", "je parle du", "non je parlais du", "je parle de", "je veux dire", "je disais", "pardon c etait", "non c etait", "j ai dit", "no i meant", "i meant", "i said")]
AGAIN = {m for m in ("encore", "encore une fois", "encore un peu", "encore plus", "recommence", "refais le", "again",
                     "once more", "do it again")}
# ce qu'est la chose, pas son nom
SORTS = {"dossier", "video", "photo", "image", "fichier", "document", "film", "musique", "morceau", "chanson",
         "folder", "file", "song", "onglet", "mail", "tab"}
PLACES = {"dossier", "documents", "document", "telechargements", "telechargement", "downloads", "bureau", "desktop"}


@dataclass
class Request:
    text: str      # la demande, telle qu'entendue
    verb: str      # premier mot de la phrase reconnue (« ouvre », « va »…)
    value: str     # la valeur extraite (nom d'application, de dossier…)


def _marker(norm: list[str], woke: bool) -> int:
    """Nombre de mots de la formule de correction au début, 0 s'il n'y en a pas. « non … » exige « Athena »."""
    for m in sorted(MARKERS, key=len, reverse=True):
        if norm[:len(m)] == m:
            return len(m)
    return 1 if woke and len(norm) > 1 and norm[0] in ("non", "no") else 0


def is_again(text: str) -> bool:
    """« encore » : toute la phrase, sinon c'est une autre demande."""
    return " ".join(tokenize(text)[1]) in AGAIN


def is_correction(text: str, woke: bool = False) -> bool:
    return is_again(text) or bool(_marker(tokenize(text)[1], woke))


def core(value: str) -> str:
    """Le nom seul : « la vidéo de cyber realm dans le dossier vidéo » -> « cyber realm »."""
    raw, norm = tokenize(value)
    while norm and (norm[0] in STOP or norm[0] in SORTS):
        raw, norm = raw[1:], norm[1:]
    for i in range(1, len(norm)):
        if norm[i] in ("dans", "in", "sur", "vers", "to", "into") or (norm[i] in ("de", "du") and norm[i + 1:i + 2] and norm[i + 1] in PLACES):
            raw = raw[:i]
            break
    return " ".join(raw)


def correct(text: str, previous: Request | None) -> str | None:
    """La demande précédente, reprise (« encore ») ou corrigée ; None si `text` n'est ni l'un ni l'autre."""
    if previous and is_again(text):
        return previous.text
    raw, norm = tokenize(text)
    skip = _marker(norm, True)
    if not previous or not skip:
        return None
    raw, norm = raw[skip:], norm[skip:]
    if "pas" in norm[1:]:                       # « la vidéo, pas le dossier »
        raw, norm = raw[:norm.index("pas", 1)], norm[:norm.index("pas", 1)]
    while norm and norm[0] in STOP:
        raw, norm = raw[1:], norm[1:]
    if not norm:
        return None
    old = core(previous.value)
    if norm[0] in ("onglet", "tab") and norm[0] in tokenize(previous.text)[1]:   # déjà un onglet : seul le nom change
        raw, norm = tokenize(core(" ".join(raw)))
        if not norm:
            return None
    elif norm[0] in ("onglet", "tab"):          # un onglet ne « s'ouvre » pas : on y va (ou on le ferme)
        name = core(" ".join(raw))
        if not name:
            return None
        close = previous.verb in ("ferme", "close")
        if norm[0] == "tab":
            return f"close the {name} tab" if close else f"go to the {name} tab"
        return f"{'ferme' if close else 'va sur'} l'onglet {name}"
    if norm[0] in SORTS:                        # la nature change : « le dossier » -> « la vidéo »
        sort, name = raw[0], core(" ".join(raw)) or old
        verb = previous.verb if previous.verb in ("ouvre", "lance", "open", "supprime", "copie") else "ouvre"
        return f"{verb} {'le' if norm[0] in ('dossier', 'fichier', 'document', 'film') else 'la'} {sort} {name}"
    before = " ".join(tokenize(previous.text)[1])
    if re.search(r"\b(marque page|favori|bookmark)\b", before) and norm[0] not in ("marque", "favori", "bookmark"):
        name = core(" ".join(raw))   # un autre nom : c'est toujours un marque-page qu'on veut
        return f"open the bookmark {name}" if previous.verb in ("open", "go") else f"ouvre le marque page {name}"
    name = " ".join(raw)
    if old and old in previous.text:
        return previous.text.replace(old, name)
    return f"{previous.verb} {name}"
