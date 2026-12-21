"""Quel mot, quelle phrase, quel paragraphe ? Le choix se fait ici, pour les pages comme pour les applications.

Un « bloc » est un morceau de texte à l'écran : {"text", "caret": position du curseur ou None, "seen": visible,
"para": un vrai paragraphe de la page, "menu": dans un menu ou un en-tête}.
Un retour à la ligne sépare aussi les paragraphes (champ de saisie, éditeur).
"""
from __future__ import annotations

import re

from .text import tokenize

_ORDINALS = {"premier": 1, "première": 1, "1er": 1, "deuxième": 2, "second": 2, "seconde": 2, "troisième": 3,
             "quatrième": 4, "cinquième": 5, "sixième": 6, "septième": 7, "huitième": 8, "neuvième": 9, "dixième": 10,
             "dernier": -1, "dernière": -1, "first": 1, "third": 3, "fourth": 4, "fifth": 5, "last": -1}
_LEAD = re.compile(r"^(?:(?:qui |which |that )?(?:contient|contains|contenant|containing|avec|with|où il y a|qui parle d[e']|"
                   r"about|sur|de|d['’])\s*|(?P<starts>qui commence par|commençant par|starting with|that starts with)\s*)", re.I)
_WHERE = re.compile(r"\s+(?:(?:sur|dans|de) (?:wikip[ée]dia|la page|cette page|la fen[êe]tre)|on (?:wikipedia|the page))$", re.I)
_SENTENCE = re.compile(r"[^.!?…\n]+(?:[.!?…]+[\"»)\]]*|$|(?=\n))")
REAL = 60   # en dessous, sur une page : un titre ou un menu plutôt qu'un paragraphe


def _spans(text: str, unit: str) -> list[tuple[int, int]]:
    pattern = {"word": r"\w+(?:['’-]\w+)*", "sentence": _SENTENCE, "paragraph": r"[^\n]+"}[unit]
    spans = []
    for m in re.finditer(pattern, text):
        a, b = m.span()
        a += len(m[0]) - len(m[0].lstrip())
        b -= len(m[0]) - len(m[0].rstrip())
        if a < b:
            spans.append((a, b))
    return spans


def _words(text: str) -> list[str]:
    return tokenize(text)[1]


def parse(spoken: str) -> tuple[int, list[str], bool]:
    """(rang demandé ou 0, mots cherchés, « commence par »)."""
    said = _WHERE.sub("", " " + spoken.strip()).strip()   # « … sur wikipédia » : où, pas quoi
    first = said.split()[0].lower() if said.split() else ""
    n = _ORDINALS.get(first, 0)
    if n:
        said = said[len(first):].strip()
    lead = _LEAD.match(said)
    starts = bool(lead and lead["starts"])
    return n, _words(said[lead.end():] if lead else said), starts


def _closeness(have: list[str], wanted: list[str], starts: bool) -> int:
    """3 : tels quels ; 2 : dans l'ordre, avec des mots non entendus entre eux (« la tour … est ») ; 0 : non."""
    size = len(wanted)
    if any(have[k:k + size] == wanted for k in ([0] if starts else range(len(have) - size + 1))):
        return 3
    if size < 3:
        return 0
    if starts:
        have = have[:size + 6]
        if have[:1] != wanted[:1]:
            return 0
    rest = iter(have)
    return 2 if all(word in rest for word in wanted) else 0


def pick(blocks: list[dict], unit: str, spoken: str = "") -> tuple[int, int, int] | None:
    """(bloc, début, fin) de ce qui est désigné, ou None."""
    n, wanted, starts = parse(spoken)
    spans = [(i, a, b) for i, block in enumerate(blocks) for a, b in _spans(block["text"], unit)]

    def content(found: list) -> list:
        """Le texte lui-même plutôt que les menus, les titres et les légendes."""
        found = [s for s in found if not blocks[s[0]].get("menu")] or found
        long = [s for s in found if s[2] - s[1] >= REAL]
        return [s for s in long if blocks[s[0]].get("para")] or long or found

    if wanted:
        if unit == "word" and len(wanted) > 1:   # « le mot porte-avions » : plusieurs mots dits, un seul écrit
            for i, block in enumerate(blocks):
                found = list(re.finditer(r"\w+", block["text"]))
                for k in range(len(found) - len(wanted) + 1):
                    group = found[k:k + len(wanted)]
                    if [w for g in group for w in _words(g[0])] == wanted:
                        return i, group[0].start(), group[-1].end()
            return None
        score = {s: _closeness(_words(blocks[s[0]]["text"][s[1]:s[2]]), wanted, starts) for s in spans}
        best = max(score.values(), default=0)
        spans = [s for s in spans if best and score[s] == best]
        if unit != "word":
            spans = content(spans)
        spans.sort(key=lambda s: not blocks[s[0]].get("seen", True))   # ce que vous voyez d'abord
    elif n:
        if unit == "paragraph":
            spans = content(spans)
    else:   # « sélectionne la phrase » : là où est le curseur
        for i, a, b in spans:
            caret = blocks[i].get("caret")
            if caret is not None and a <= caret <= b:
                return i, a, b
        if unit == "word":
            return None
        spans = content([s for s in spans if blocks[s[0]].get("seen", True)])
    if not spans:
        return None
    index = n - 1 if n > 0 else len(spans) + n if n < 0 else 0
    return spans[index] if 0 <= index < len(spans) else None
