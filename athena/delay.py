"""Actions différées : « ferme-la après cinq secondes », « attends dix secondes puis … »."""
from __future__ import annotations

from .text import is_number_token, parse_duration, tokenize

MARKERS = {"apres", "dans", "after", "in"}
UNITS = {"seconde", "secondes", "minute", "minutes", "heure", "heures", "second", "seconds", "hour", "hours"}
WAIT = {"attends", "attend", "attendre", "patiente", "wait"}
LONGEST = 3600


def take(clause: str) -> tuple[str, int]:
    """(la demande sans son délai, délai en secondes ; 0 s'il n'y en a pas)."""
    raw, norm = tokenize(clause)
    for i, word in enumerate(norm):
        start = i + 3 if norm[i:i + 3] == ["au", "bout", "de"] else i + 1 if word in MARKERS | WAIT else None
        if start is None:
            continue
        end = start
        while end < len(norm) and (is_number_token(norm[end]) or norm[end] in ("un", "une", "a", "an", "et", "and")):
            end += 1
        if end >= len(norm) or norm[end] not in UNITS:
            continue
        seconds = parse_duration(norm[start:end + 1])
        if seconds and seconds <= LONGEST:
            return " ".join(raw[:i] + raw[end + 1:]), seconds
    return clause, 0
