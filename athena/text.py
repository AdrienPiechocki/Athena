"""Normalisation du texte et analyse des nombres (FR/EN)."""
from __future__ import annotations

import re
import unicodedata

# Mots vides ignorés pour le score (FR + EN). "on/off/up/down" restent significatifs.
STOP = frozenset(
    """le la les l un une des de du d a au aux et en dans sur pour s il te plait stp svp
    moi me ma mon mes je tu peux pouvez veux voudrais ce cette ces pourcent
    the an to of please my i can you could would for in at and it now percent percentage""".split()
)


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def tokenize(text: str) -> tuple[list[str], list[str]]:
    """Renvoie (tokens bruts en minuscules, tokens normalisés sans accents), même longueur."""
    raw = re.findall(r"[^\W_]+", text.lower())
    return raw, [strip_accents(t) for t in raw]


_NUM: dict[str, int] = {}
for _i, _w in enumerate("zero un deux trois quatre cinq six sept huit neuf dix onze douze treize quatorze quinze seize".split()):
    _NUM[_w] = _i
_NUM["une"] = 1
_NUM.update(vingt=20, vingts=20, trente=30, quarante=40, cinquante=50, soixante=60)
for _i, _w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
    "fifteen sixteen seventeen eighteen nineteen".split()
):
    _NUM[_w] = _i
_NUM.update(twenty=20, thirty=30, forty=40, fifty=50, sixty=60, seventy=70, eighty=80, ninety=90)
_HUNDRED = {"cent", "cents", "hundred"}
_CONNECT = {"et", "and"}


def is_number_token(t: str) -> bool:
    return t.isdigit() or t in _NUM or t in _HUNDRED


def parse_number(tokens: list[str]) -> int | None:
    """'soixante dix' -> 70, 'quatre vingt onze' -> 91, 'twenty five' -> 25, '42' -> 42."""
    total, seen, i = 0, False, 0
    while i < len(tokens):
        t = tokens[i]
        if t.isdigit():
            total += int(t)
        elif t == "quatre" and i + 1 < len(tokens) and tokens[i + 1] in ("vingt", "vingts"):
            total += 80
            i += 1
        elif t in _HUNDRED:
            total = (total or 1) * 100
        elif t in _NUM:
            total += _NUM[t]
        elif t in _CONNECT:
            i += 1
            continue
        else:
            return None
        seen = True
        i += 1
    return total if seen else None


def best_number_run(norm: list[str], used: list[bool]) -> tuple[list[int], int] | None:
    """Plus longue suite de tokens libres formant un nombre. Renvoie (indices, valeur)."""
    best: tuple[list[int], int] | None = None
    i, n = 0, len(norm)
    while i < n:
        if used[i] or not (is_number_token(norm[i])):
            i += 1
            continue
        j = i
        while j + 1 < n and not used[j + 1] and (is_number_token(norm[j + 1]) or norm[j + 1] in _CONNECT):
            j += 1
        while j > i and norm[j] in _CONNECT:  # pas de connecteur en fin de suite
            j -= 1
        idx = list(range(i, j + 1))
        val = parse_number([norm[k] for k in idx])
        if val is not None and (best is None or len(idx) > len(best[0])):
            best = (idx, val)
        i = j + 1
    return best
