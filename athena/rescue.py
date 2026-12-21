"""Rattraper une langue qui fourche : « mélodieux à une minute vingt » pour « mets l'audio à une minute vingt ».

Quand rien n'est compris, Vosk réécoute la même phrase en n'acceptant que les phrases du catalogue. Une grammaire
fermée force ce qu'elle entend vers une phrase connue : ce qui en sort est proposé, jamais exécuté sans « oui ».
Seules les commandes dont les valeurs sont des nombres ou des durées s'y prêtent : on peut en énumérer les mots.
"""
from __future__ import annotations

import re

from .commands import SLOT_RE
from .retrieval import Phrase

MIN_CONFIDENCE = 0.7    # plus bas que pour un nom : une question précède l'exécution

_FR = ("zéro un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize "
       "dix_sept dix_huit dix_neuf").split()
_EN = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
       "seventeen eighteen nineteen").split()


def number(n: int, lang: str) -> str:
    """0 à 100 en toutes lettres, tel que le modèle les transcrit."""
    if lang == "en":
        tens = "twenty thirty forty fifty sixty seventy eighty ninety".split()
        if n < 20:
            return _EN[n]
        if n == 100:
            return "one hundred"
        return tens[n // 10 - 2] + (f" {_EN[n % 10]}" if n % 10 else "")
    if n < 20:
        return _FR[n].replace("_", " ")
    if n == 100:
        return "cent"
    if n >= 80:
        return "quatre vingt" + (f" {number(n - 80, lang)}" if n > 80 else "s")
    ten = 6 if n >= 60 else n // 10
    head, rest = ("vingt trente quarante cinquante soixante".split())[ten - 2], n - ten * 10
    if not rest:
        return head
    return f"{head} {'et ' if rest in (1, 11) else ''}{number(rest, lang)}"


def _values(lang: str) -> list[str]:
    """Les nombres et les durées, à part : la grammaire les recombine avec le début des phrases."""
    numbers = [number(n, lang) for n in range(101)]
    units = (("heure", "heures"), ("minute", "minutes"), ("seconde", "secondes")) if lang == "fr" else \
        (("hour", "hours"), ("minute", "minutes"), ("second", "seconds"))
    one = "une" if lang == "fr" else "one"
    out = numbers + [f"{one} {u}" for u, _ in units]
    out += [f"{n} {u}" for n in numbers[2:61] for _, u in units[1:]]
    out += [f"{one} {units[1][0]} {n}" for n in numbers[2:60]]
    return out


def _usable(phrases: list[Phrase]):
    for p in phrases:
        if p.command.confirm:   # « éteins l'ordinateur » ne se devine pas
            continue
        specs = [p.command.slots.get(s, {}) for s in p.slots]
        if all(s.get("type") == "int" or s.get("duration") for s in specs):
            yield p


def grammar(phrases: list[Phrase], lang: str, wake: str) -> list[str]:
    """Les phrases possibles, avec et sans le mot d'éveil ; [] s'il n'y a rien à proposer."""
    out: dict[str, None] = {}
    valued = False
    for p in _usable(phrases):
        sample = lambda m: (number(20, lang) if p.command.slots[m[1]].get("type") == "int" else
                            ("une minute " if lang == "fr" else "one minute ") + number(20, lang))
        text = SLOT_RE.sub(sample, p.template)
        out[text] = out[f"{wake} {text}"] = None
        valued = valued or bool(p.slots)
    if not out:
        return []
    return [*out, *(_values(lang) if valued else []), "[unk]"]


def is_sentence(text: str, phrases: list[Phrase], lang: str) -> bool:
    """`text` est-il exactement une phrase du catalogue ? La grammaire recombine les mots (« ferme l'onglet
    reporte quoi »), et la recherche floue s'en contenterait."""
    numbers = "|".join(sorted((number(n, lang) for n in range(101)), key=len, reverse=True))
    units = "heure|minute|seconde" if lang == "fr" else "hour|minute|second"
    one = "une" if lang == "fr" else "one"
    alone = "heure|minute" if lang == "fr" else "hour|minute"
    part = rf"(?:(?:{one}|{numbers}) (?:{units})s?|{alone})"   # « à minute vingt » : « une » s'avale
    duration = rf"{part}(?: (?:{part}|{numbers}))*"
    for p in _usable(phrases):
        pattern = "".join(
            (numbers if p.command.slots[piece].get("type") == "int" else duration).join(("(?:", ")"))
            if i % 2 else re.escape(piece) for i, piece in enumerate(SLOT_RE.split(p.template)))
        if re.fullmatch(pattern, text):
            return True
    return False
