"""Normalisation du texte et analyse des nombres (FR/EN)."""
from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

# Mots vides ignorés pour le score (FR + EN). "on/off/up/down" restent significatifs.
STOP = frozenset(
    """le la les l un une des de du d a au aux et en dans sur pour s il te plait stp svp
    moi me ma mon mes je tu peux pouvez veux voudrais ce cette ces pourcent
    the an to of please my i can you could would for in at and it now percent percentage
    j que qu demande demander aimerais aimerai souhaite besoin pourrais pourriez voudrait merci alors bon ok
    want need like ask thanks hey also too aussi encore maintenant dedans
    entier entiere entierement complet complete completement totalement whole entirely fully completely""".split()
)

# Infinitifs/formes irrégulières ramenés à l'impératif des phrases du catalogue ("je veux aller sur…").
IRREGULAR = {"mettre": "mets", "mettez": "mets", "mettons": "mets",
             "sang": "son",   # « mets le sang sur le stream »
             "mais": "mets", "met": "mets", "mait": "mets",  # homophones entendus par Vosk (« mais le volume »)
             "eteindre": "eteins", "eteignez": "eteins",
             "aller": "va", "allez": "va", "vais": "va", "vas": "va", "vat": "va", "voir": "affiche", "montrer": "affiche"}


def strip_accents(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


USER_ALIASES: dict[str, str] = {}   # mot mal entendu -> mot voulu (config.yaml `word_aliases` + aliases.yaml)


def norm_word(w: str) -> str:
    return strip_accents(w.strip().lower())


def set_word_aliases(aliases: dict[str, str]) -> None:
    USER_ALIASES.clear()
    USER_ALIASES.update({norm_word(k): norm_word(v) for k, v in aliases.items() if k and v})


def tokenize(text: str) -> tuple[list[str], list[str]]:
    """Renvoie (tokens bruts en minuscules, tokens normalisés sans accents), même longueur."""
    raw = re.findall(r"[^\W_]+", text.lower())
    return raw, [USER_ALIASES.get(n) or IRREGULAR.get(n, n) for n in map(strip_accents, raw)]


PREFIX_SIM = 0.951  # valeur réservée : « même verbe / même mot fléchi » (ouvre/ouvrir, actif/actifs)


def _similar(a: str, b: str) -> float:
    if a == b:
        return 1.0
    if min(len(a), len(b)) >= 4 and a[:4] == b[:4] and abs(len(a) - len(b)) <= 3:
        return PREFIX_SIM
    return SequenceMatcher(None, a, b).ratio()


def similar(a: str, b: str) -> float:
    """Similarité de deux mots. Des formes d'un même verbe (ouvre/ouvrir, open/opening) comptent comme proches,
    y compris avec le préfixe « re- » (remets/mets, relance/lance, recherche/cherche)."""
    s = _similar(a, b)
    if s < 0.84:
        for x, y in ((a, b), (b, a)):
            if x.startswith("re") and len(x) >= 5 and _similar(x[2:], y) >= 0.84:
                return PREFIX_SIM
    return s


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
_NUM.update(premier=1, premiere=1, second=2, seconde=2, deuxieme=2, troisieme=3, quatrieme=4, cinquieme=5,
            sixieme=6, septieme=7, huitieme=8, neuvieme=9, dixieme=10, first=1, third=3, fourth=4, fifth=5,
            sixth=6, seventh=7, eighth=8, ninth=9, tenth=10)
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


_ORDINAL = re.compile(r"premiere?|seconde?|.+ieme|first|third|.+th")


def is_cardinal(t: str) -> bool:
    return is_number_token(t) and not _ORDINAL.fullmatch(t)


def number_run(words: list[str], start: int) -> tuple[int, int] | None:
    """Le nombre dit à partir de `start` : (indice après lui, valeur). « un » seul est un article."""
    if not is_cardinal(words[start]) or words[start] in ("un", "une"):
        return None
    end = start + 1
    while end < len(words):
        if is_cardinal(words[end]):
            end += 1
        elif words[end] in _CONNECT and end + 1 < len(words) and is_cardinal(words[end + 1]):
            end += 2
        else:
            break
    value = parse_number(words[start:end])
    return None if value is None else (end, value)


def digits(words: list[str]) -> list[str]:
    """« route deux cent un » -> ["route", "201"] : un nom s'écrit avec des chiffres."""
    out, i = [], 0
    while i < len(words):
        run = number_run(words, i)
        out.append(str(run[1]) if run else words[i])
        i = run[0] if run else i + 1
    return out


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
        if len(idx) == 1 and norm[i] in ("un", "une") and norm[i + 1:i + 2] in (["peu"], ["petit"]):
            i = j + 1  # « un peu » : quantité, pas le nombre 1
            continue
        val = parse_number([norm[k] for k in idx])
        if val is not None and (best is None or len(idx) > len(best[0])):
            best = (idx, val)
        i = j + 1
    return best


_UNITS = {"heure": 3600, "heures": 3600, "hour": 3600, "hours": 3600, "minute": 60, "minutes": 60,
          "seconde": 1, "secondes": 1, "second": 1, "seconds": 1}


def parse_duration(tokens: list[str]) -> int | None:
    """« cinq minutes trente », « une heure et demie » -> secondes ; None sans unité ou avec un autre mot."""
    total, unit, run = 0, 0, []
    for t in [t for t in tokens if t not in ("a", "de", "the", "to", "by")]:
        if t in _UNITS:
            n = parse_number(run) if run else 1   # « une minute » : « une » est un mot vide, déjà retiré
            if n is None:
                return None
            unit, run = _UNITS[t], []
            total += n * unit
        elif t in ("demie", "demi", "half") and unit > 1:
            total, run = total + unit // 2, []
        elif is_number_token(t) or t in ("et", "and"):
            run.append(t)
        else:
            return None
    if run and unit:   # « cinq minutes trente » : le reste est dans l'unité du dessous
        n = parse_number(run)
        if n is not None:
            total += n * (unit // 60 or 1)
    return total if unit else None
