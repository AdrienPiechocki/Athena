"""Récupération : BM25 sur les phrases d'exemple, puis alignement tenant compte des slots.

Aucun modèle de langage : tout est lexical et déterministe.
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field

from . import browser
from .commands import SLOT_RE, Command
from .text import PREFIX_SIM, strip_accents, STOP, best_number_run, is_number_token, parse_duration, similar, tokenize

FUZZY = 0.84  # similarité minimale entre un mot dit et un mot attendu


@dataclass
class Phrase:
    command: Command
    template: str
    lits: list[str]
    slots: list[str]


@dataclass
class Match:
    command: Command
    lang: str
    slots: dict[str, str | int]
    score: float
    phrase: str
    matched: int = field(default=0, compare=False)
    typed: int = field(default=0, compare=False)  # slots numériques remplis
    delay: int = field(default=0, compare=False)   # secondes à attendre avant de l'exécuter
    kinds: tuple[str, ...] = field(default=(), compare=False)  # la situation où elle a été comprise


class BM25:
    def __init__(self, docs: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.docs, self.k1, self.b = docs, k1, b
        self.avg = sum(map(len, docs)) / max(len(docs), 1)
        self.tf = [Counter(d) for d in docs]
        df = Counter(t for d in docs for t in set(d))
        n = len(docs)
        self.idf = {t: math.log(1 + (n - f + 0.5) / (f + 0.5)) for t, f in df.items()}

    def scores(self, query: list[str]) -> list[float]:
        out = []
        for tf, doc in zip(self.tf, self.docs):
            s = 0.0
            for t in query:
                f = tf.get(t, 0)
                if f:
                    s += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * len(doc) / self.avg))
            out.append(s)
        return out


class Retriever:
    def __init__(self, commands: list[Command], lang: str, k: int = 40):   # 12 : les phrases « … vidéo » évinçaient « ouvre {app} »
        self.lang, self.k = lang, k
        self.phrases: list[Phrase] = []
        for cmd in commands:
            for tpl in cmd.phrases.get(lang, []):
                lits = [t for t in tokenize(SLOT_RE.sub(" ", tpl))[1] if t not in STOP]
                if lits:
                    self.phrases.append(Phrase(cmd, tpl, lits, SLOT_RE.findall(tpl)))
        self.bm25 = BM25([p.lits for p in self.phrases])
        self.vocab = list(self.bm25.idf)

    def __bool__(self) -> bool:
        return bool(self.phrases)

    FUSED_HEADS = ("le", "la", "les", "l", "un", "une", "du", "de", "des", "au", "ce", "cet", "mon", "ma")

    def _unfuse(self, raw: list[str], norm: list[str]) -> tuple[list[str], list[str]] | None:
        """« leçon » (entendu pour « le son ») : un mot inconnu = article + mot du vocabulaire, prononcés pareil."""
        out_r, out_n, changed = [], [], False
        for r, n in zip(raw, norm):
            if n not in self.bm25.idf and len(n) >= 4:
                sound = r.replace("ç", "s")
                for h in self.FUSED_HEADS:
                    rest = strip_accents(sound)[len(h):]
                    if strip_accents(sound).startswith(h) and len(rest) >= 2:
                        close = max(self.vocab, key=lambda v: similar(rest, v))
                        if similar(rest, close) >= 0.95:
                            out_r += [h, close]; out_n += [h, close]; changed = True
                            break
                else:
                    out_r.append(r); out_n.append(n)
                continue
            out_r.append(r); out_n.append(n)
        return (out_r, out_n) if changed else None

    def search(self, text: str) -> list[Match]:
        raw, norm = tokenize(text)
        if not norm or not self.phrases:
            return []
        res = self._search(raw, norm)
        alt = self._unfuse(raw, norm)
        if alt:  # seconde lecture, retenue seulement si elle est meilleure
            res2 = self._search(*alt)
            if res2 and (not res or _key(res2[0]) > _key(res[0])):
                return res2
        return res

    def _search(self, raw: list[str], norm: list[str]) -> list[Match]:
        # Étape 1 — récupération : BM25 (les mots inconnus sont rapprochés du vocabulaire)
        q = []
        for t in norm:
            if t in self.bm25.idf:
                q.append(t)
            else:
                close = max(self.vocab, key=lambda v: similar(t, v))
                if similar(t, close) >= 0.8:
                    q.append(close)
        scores = self.bm25.scores(q)
        top = sorted(range(len(scores)), key=scores.__getitem__, reverse=True)[: self.k]
        # Étape 2 — alignement + remplissage des slots
        best: dict[str, Match] = {}
        for i in top:
            if scores[i] <= 0:
                break
            m = self._align(raw, norm, self.phrases[i])
            if m and (m.command.id not in best or _key(m) > _key(best[m.command.id])):
                best[m.command.id] = m
        return sorted(best.values(), key=_key, reverse=True)

    @staticmethod
    def _in_place(norm: list[str], ph: Phrase, where: list[int]) -> bool:
        """Slot `rest` (« copie {what} ») : la phrase COMMENCE par les mots qui précèdent le slot et FINIT par
        ceux qui le suivent. Sinon un mot de la valeur (un nom de fichier) passerait pour la commande."""
        if not any(ph.command.slots.get(s, {}).get("type") == "rest" for s in ph.slots):
            return True
        before = [t for t in tokenize(ph.template.split("{")[0])[1] if t not in STOP]
        content = [i for i, t in enumerate(norm) if t not in STOP]
        after = len(ph.lits) - len(before)
        return len(where) == len(ph.lits) and where == content[:len(before)] + content[len(content) - after:]

    def _align(self, raw: list[str], norm: list[str], ph: Phrase) -> Match | None:
        n = len(norm)
        used = [False] * n
        where: list[int] = []   # position de chaque mot de la phrase retrouvé
        matched = 0
        weight = 0.0  # exacte : 1 ; forme fléchie (ouvrir/ouvre) : 0.98 ; approximative : 0.9 (konsole ≠ console)
        for lit in ph.lits:
            bi, bs = None, 0.0
            for i, t in enumerate(norm):
                if not used[i]:
                    s = similar(t, lit)
                    if s > bs:
                        bi, bs = i, s
            if bi is not None and bs >= FUZZY:
                used[bi] = True
                where.append(bi)
                matched += 1
                weight += 1.0 if bs == 1.0 else 0.98 if bs == PREFIX_SIM else 0.9
        if not matched or not self._in_place(norm, ph, where):
            return None
        values: dict[str, str | int] = {}
        slot_cost = 1.0
        for name in sorted(ph.slots, key=lambda n: ph.command.slots.get(n, {}).get("type") != "int"):
            spec = ph.command.slots.get(name, {})
            if spec.get("type") == "int":
                run = best_number_run(norm, used)
                if not run:
                    return None
                idx, val = run
                after = norm[idx[-1] + 1: idx[-1] + 3]
                if len(after) == 2 and after[0] == "pour" and after[1] in ("cent", "cents"):
                    idx = idx + [idx[-1] + 1, idx[-1] + 2]  # « trente pour cent » : « cent » n'est pas un 2e nombre
                val = max(spec.get("min", val), min(spec.get("max", val), val))
                values[name] = val
            else:
                lo, hi = _segment(ph, name, norm, where)
                free = [i for i in range(lo, hi) if not used[i] and norm[i] not in STOP]
                if not free:
                    return None
                if spec.get("closes") and any(i > free[-1] for i in range(n) if not used[i] and norm[i] not in STOP):
                    return None
                if spec.get("closes") and where and max(where) != max(i for i in range(n) if norm[i] not in STOP):
                    return None   # « … dans le champ » : rien après, sinon c'est le nom du champ
                idx = [i for i in range(free[0], free[-1] + 1) if not used[i]]
                if spec.get("bare") and idx[0] and norm[idx[0] - 1] in Retriever.FUSED_HEADS:
                    return None   # « retire minecraft » retire ce mot ; « retire le son » est une autre demande
                if len([i for i in idx if norm[i] not in STOP]) > spec.get("max_words", 99):
                    return None  # trop long pour un nom : c'est une phrase de conversation, pas une commande
                # « route deux cent un » : ce « un » final est un chiffre, pas un article
                j = idx[-1] + 1
                j += norm[j:j + 1] == ["et"]
                if is_number_token(norm[idx[-1]]) and j == n - 1 and norm[j] in ("un", "une") and not used[j]:
                    idx += range(idx[-1] + 1, n)
                values[name] = " ".join(raw[i] for i in idx)
                if spec.get("duration") and parse_duration([norm[i] for i in idx]) is None:
                    return None   # « mets la vidéo à fond » n'est pas un moment de la vidéo
                if spec.get("duration") and _other_preposition(ph.template, name, norm[:idx[0]]):
                    return None   # « avance DE trente secondes » n'est pas « avance À trente secondes »
                if spec.get("ordinal"):   # « ouvre LE DERNIER mail » ; « ouvre proton mail » est un nom
                    words = [norm[i] for i in idx if norm[i] not in STOP and norm[i] != "e"]
                    if not words or not all(is_number_token(w) or w in ("dernier", "derniere", "last", "numero", "number")
                                            for w in words):
                        return None
                if spec.get("type") == "browser" and browser.named(values[name]) is None:
                    return None  # « nouvel onglet dans X » : X doit être un navigateur
                if spec.get("type") == "audio" and not (
                        {"de", "du", "d", "of", "sur", "on"} & set(norm[max(idx[0] - 2, 0):idx[0]])
                        or norm[idx[-1] + 1:idx[-1] + 2] == ["volume"]
                        or norm[idx[-1] + 1:idx[-1] + 3] == ["en", "son"]):   # « remets le stream en son »
                    return None  # « volume DE X » : sinon un verbe mal entendu passerait pour un flux
                # un champ libre très large ne doit pas écraser une phrase plus précise qui comprend ces mots
                slot_cost *= 1 - min(0.1, 0.02 * (sum(norm[i] not in STOP for i in idx) - 1))
            for i in idx:
                used[i] = True
        extras = sum(1 for i in range(n) if not used[i] and norm[i] not in STOP)
        score = (weight / len(ph.lits)) * (matched / (matched + extras)) * slot_cost
        return Match(ph.command, self.lang, values, round(score, 3), ph.template, matched,
                     sum(isinstance(v, int) for v in values.values()))


def _segment(ph: Phrase, name: str, norm: list[str], where: list[int]) -> tuple[int, int]:
    """Les mots où chercher ce slot. Deux valeurs libres (« écris {text} dans le champ {what} ») se partagent la
    phrase au mot qui les sépare ; sinon la première prendrait tout."""
    free = [s for s in ph.slots if ph.command.slots.get(s, {}).get("type") != "int"]
    lo, hi = 0, len(norm)
    if len(free) < 2:
        return lo, hi
    at = free.index(name)
    for other, after in ((free[at - 1] if at else None, False), (free[at + 1] if at + 1 < len(free) else None, True)):
        if other is None:
            continue
        first, second = (name, other) if after else (other, name)
        between = ph.template.split("{" + first + "}")[1].split("{" + second + "}")[0]
        cut = [i for i in where for lit in tokenize(between)[1] if lit not in STOP and similar(norm[i], lit) >= FUZZY]
        if cut:
            lo, hi = (lo, min(cut)) if after else (max(cut) + 1, hi)
    return lo, hi


def _other_preposition(template: str, slot: str, before: list[str]) -> bool:
    """La phrase attend « à {what} » et on a dit « de … » (ou l'inverse) : mots vides, mais sens contraire."""
    expected = tokenize(template.split("{" + slot + "}")[0])[1][-1:]
    said = ["de" if w == "d" else w for w in before if w not in ("un", "une")][-1:]
    return bool(expected and said) and {expected[0], said[0]} == {"a", "de"}


def _key(m: Match) -> tuple[float, int, int]:
    return (m.score, m.matched, m.typed)  # à score égal, la phrase la plus spécifique gagne
