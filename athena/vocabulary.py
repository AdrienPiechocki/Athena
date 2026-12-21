"""Noms propres et d'entreprises (ANFR, Proton…), que la reconnaissance libre remplace par des mots sans rapport.

Vosk réécoute la même phrase en sachant quels noms sont possibles (« grammaire ») : ceux ajoutés par
`athena word add`, et ceux que l'on a sous les yeux (expéditeurs affichés, onglets, marque-pages, applications).
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Callable

import yaml

from .config import config_dir
from .text import STOP, strip_accents, tokenize

MAX_NAMES = 60          # au-delà les noms se gênent : avec 150, « Ubisoft » devenait « editor »
MIN_CONFIDENCE = 0.85   # mesuré : ≥ 0,92 sur les noms justes, 0,64 sur une phrase sans rapport

TEMPLATES = {
    "fr": ["ouvre {}", "lance {}", "va sur {}", "affiche {}", "ferme {}", "quitte {}", "clique sur {}", "clique sur le bouton {}", "fais un clic droit sur {}", "clic droit sur {}",
           "clique sur le mail de {}", "ouvre le mail de {}", "ouvre le message de {}", "va sur l'onglet {}",
           "ferme l'onglet {}", "écris à {}",
           "va sur le site de {}", "va sur le site web de {}", "ouvre le site de {}", "ouvre le site web de {}",
           "ferme {} complètement", "quitte {}", "ouvre la vidéo de {}", "ouvre le stream de {} sur twitch", "va sur la chaîne de {} sur twitch", "lance la vidéo de {}", "ouvre la vidéo {}", "lance la vidéo {}", "ouvre ma conversation avec {}", "cherche {}"],
    "en": ["open {}", "launch {}", "go to {}", "show {}", "close {}", "quit {}", "click on {}",
           "click on the email from {}", "open the mail from {}", "open the email from {}", "go to the {} tab",
           "close the {} tab", "write to {}",
           "go to the {} website", "open the {} website", "open the video {}", "play the video {}", "open my conversation with {}", "search for {}"],
}


def path() -> Path:
    return config_dir() / "vocabulary.yaml"


def read() -> dict[str, str]:
    """{nom écrit: prononciation (vide = déduite du nom)}."""
    data = yaml.safe_load(path().read_text()) if path().exists() else None
    return {str(k): str(v or "") for k, v in (data or {}).items()}


def write(words: dict[str, str]) -> None:
    path().parent.mkdir(parents=True, exist_ok=True)
    path().write_text("# nom: prononciation, en mots ordinaires (vide = déduite)   (géré par `athena word`)\n"
                      + (yaml.safe_dump(words, allow_unicode=True) if words else ""))


def pronounce(name: str, known: Callable[[str], bool]) -> list[str]:
    """Façons de dire `name` avec des mots que le modèle connaît : « ANFR » -> « a n f r »."""
    out: list[str] = []
    words = re.findall(r"[^\W_]+", name)
    if len(words) == 1 and words[0].isupper() and 2 <= len(words[0]) <= 5:
        out.append(" ".join(words[0].lower()))          # sigle épelé
        if len(words[0]) >= 4 and words[0][0] == "A":   # « de ANFR » : le « a » se fond dans le mot d'avant
            out.append(" ".join(words[0][1:].lower()))
    parts: list[str] = []
    for w in (w.lower() for w in words):
        if known(w):
            parts.append(w)
            continue
        split = next(((w[:i], w[i:]) for i in range(len(w) - 3, 2, -1) if known(w[:i]) and known(w[i:])), None)
        if not split:                                   # « nextcloud » -> « next cloud » ; sinon on renonce
            return out
        parts += split
    if parts:
        out.append(" ".join(parts))
    return out


def names_in(label: str) -> list[str]:
    """Noms propres d'un titre ou d'une ligne de mail : suites de 1 à 3 mots à majuscule."""
    out: list[str] = []
    for run in re.findall(r"\b[A-ZÀ-Ý][\w]+(?: [A-ZÀ-Ý][\w]+){0,2}", label):
        words = run.split()
        for w in ([run] if len(words) > 1 else []) + words:
            if len(w) >= 3 and strip_accents(w.lower()) not in STOP:
                out.append(w)
    return out


def collect(user: dict[str, str], contacts: list[str], seen: list[str], apps: list[str]) -> dict[str, str]:
    """Candidats, les plus utiles d'abord : ajoutés (jamais coupés), contacts, affichés à l'écran, applications."""
    out = dict(user)
    have = {n.lower() for n in out}
    for name in [*contacts, *(n for label in seen for n in names_in(label)), *apps]:
        if strip_accents(name.lower()) == "athena":
            continue
        if len(out) >= MAX_NAMES:
            break
        if name.lower() not in have:
            have.add(name.lower())
            out[name] = ""
    return out


def grammar(names: dict[str, str], lang: str, wake: str, known: Callable[[str], bool]) -> tuple[list[str], dict[str, str]]:
    """(phrases possibles, {ce qui sera transcrit: nom écrit})."""
    said: dict[str, str] = {}
    # « Proton Mail » ne doit pas faire de « mail » un nom : il remplacerait les mots des commandes
    common = {w for ts in TEMPLATES.values() for t in ts for w in re.findall(r"[^\W_]+", t)} | {"mail", "go", "email"}
    for name, how in names.items():
        for p in ([how.lower()] if how else pronounce(name, known)):
            if p not in common and strip_accents(p) not in STOP:
                said.setdefault(p, name)
    if not said:
        return [], {}
    phrases = [f"{prefix}{t.format(p)}" for t in TEMPLATES.get(lang, []) for p in said for prefix in (f"{wake} ", "")]
    return phrases + ["[unk]"], said


def restore(text: str, said: dict[str, str]) -> str | None:
    """Remet le nom écrit à la place de sa prononciation ; None si aucun nom n'a été entendu."""
    for p in sorted(said, key=len, reverse=True):
        new, n = re.subn(rf"(?<![\w]){re.escape(p)}(?![\w])", lambda _: said[p].lower(), text)
        if n:
            return new
    return None
