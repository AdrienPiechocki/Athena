"""Cerveau d'Athena : wakeword -> récupération -> (confirmation) -> exécution."""
from __future__ import annotations

import time
from difflib import SequenceMatcher
from typing import Callable

from . import browser, context, fileops, memory
from .commands import SLOT_RE, Command
from .executor import execute
from .retrieval import Match, Retriever
from .text import is_number_token, strip_accents, tokenize

TXT = {
    "fr": {"listening": "Oui ?", "unknown": "Je n'ai pas compris", "sure": "Êtes-vous sûr ?", "cancel": "Annulé"},
    "en": {"listening": "Yes?", "unknown": "Sorry, I didn't understand", "sure": "Are you sure?", "cancel": "Cancelled"},
}
CONJ = {"et", "and", "puis", "ensuite", "then"}  # séparent deux commandes dans une même phrase
YES = {"oui", "ouais", "confirme", "yes", "yeah", "confirm", "sure"}
NO = {"non", "annule", "no", "cancel", "stop"}


class Engine:
    def __init__(self, cfg: dict, commands: list[Command], dry_run: bool = False,
                 speaker: Callable[[str, str], None] | None = None):
        self.cfg, self.dry_run, self.speaker = cfg, dry_run, speaker
        memory.simulate(dry_run)
        self.registry = {c.id: c for c in commands}
        self.retrievers = {l: r for l in cfg["languages"] if (r := Retriever(commands, l))}
        self.wakes = [strip_accents(w.lower()) for w in cfg["wakewords"]]
        self.armed_until = 0.0
        self.followup_until = 0.0              # « maintenant, ouvre-le » sans redire « Athena »
        self.queued: list[Match] = []          # suite d'une phrase composée, en attente d'une réponse
        self.pending: tuple[Match, float, context.Context] | None = None

    # -- sortie ---------------------------------------------------------
    def say(self, text: str, lang: str) -> None:
        if text:
            print(f"  Athena : {text}")
            if self.speaker and self.cfg["feedback"] == "speak":
                self.speaker(text, lang)

    # -- wakeword -------------------------------------------------------
    def _is_wake(self, token: str) -> bool:
        sim = self.cfg["wake_similarity"]
        return len(token) >= 4 and any(token == w or SequenceMatcher(None, token, w).ratio() >= sim for w in self.wakes)

    def split_wake(self, text: str) -> tuple[bool, str]:
        """(wakeword trouvé ?, texte restant sans le wakeword)."""
        raw, norm = tokenize(text)
        for i, t in enumerate(norm):
            if self._is_wake(t):
                return True, " ".join(raw[:i] + raw[i + 1:])
            if i + 1 < len(norm) and self._is_wake(t + norm[i + 1]):  # "a tena" -> "atena"
                return True, " ".join(raw[:i] + raw[i + 2:])
        return False, text

    # -- recherche ------------------------------------------------------
    def best_match(self, texts: dict[str, str]) -> Match | None:
        best: Match | None = None
        for lang, text in texts.items():
            r = self.retrievers.get(lang)
            if r and text:
                found = r.search(text)
                if found and (best is None or (found[0].score, found[0].matched, found[0].typed) > (best.score, best.matched, best.typed)):
                    best = found[0]
        return best if best and best.score >= self.cfg["threshold"] else None

    # -- phrases composées : « ferme l'onglet actif et l'explorateur de fichiers » --
    @staticmethod
    def split_clauses(text: str) -> list[str]:
        raw, norm = tokenize(text)
        clauses: list[list[str]] = [[]]
        for i, (r, n) in enumerate(zip(raw, norm)):
            inside_number = 0 < i < len(norm) - 1 and is_number_token(norm[i - 1]) and is_number_token(norm[i + 1])
            if n in CONJ and not inside_number:  # « vingt et un » reste un seul nombre
                clauses.append([])
            else:
                clauses[-1].append(r)
        return [" ".join(c) for c in clauses if c]

    @staticmethod
    def head_verb(phrase: str) -> str:
        """Premier mot de la phrase d'exemple (« ferme l'onglet {tab} » -> « ferme »), hérité par « … et l'explorateur »."""
        raw = tokenize(SLOT_RE.sub(" ", phrase))[0]
        return raw[0] if raw else ""

    def _clause_match(self, retriever: Retriever, clause: str, head: str) -> Match | None:
        """Meilleure lecture d'une partie de phrase, seule ou avec le verbe de la partie précédente."""
        cands = []
        for text in ([clause, f"{head} {clause}"] if head else [clause]):
            found = retriever.search(text)
            if found and found[0].score >= self.cfg["threshold"]:
                cands.append(found[0])
        return max(cands, key=lambda m: (m.score, m.matched)) if cands else None

    def plan_compound(self, texts: dict[str, str]) -> list[Match] | None:
        """Liste de commandes si la phrase en contient plusieurs, sinon None (comportement habituel).

        On ne découpe pas quand « et » peut faire partie d'une valeur (recherche, pseudo : `joined`),
        ni quand une commande demande confirmation.
        """
        best: tuple[float, list[Match]] | None = None
        for lang, text in texts.items():
            r = self.retrievers.get(lang)
            clauses = self.split_clauses(text) if r and text else []
            if len(clauses) < 2:
                continue
            whole = r.search(text)
            if whole and whole[0].score >= self.cfg["threshold"] and any(
                    sp.get("joined") and CONJ & set(tokenize(str(whole[0].slots.get(name, "")))[1])
                    for name, sp in whole[0].command.slots.items()) \
                    and memory.REF not in tokenize(clauses[-1])[1]:   # « … et ouvre-le » est une 2e commande
                continue   # le « et » est DANS la valeur (« Tom et Jerry »)
            plan, head = [], ""
            for c in clauses:
                m = self._clause_match(r, c, head)
                if not m:
                    plan = []
                    break
                plan.append(m)
                head = self.head_verb(m.phrase) or head
            if len(plan) >= 2 and not any(m.command.confirm for m in plan):
                score = min(m.score for m in plan)
                if best is None or score > best[0]:
                    best = (score, plan)
        return best[1] if best else None

    # -- flux principal -------------------------------------------------
    def on_utterance(self, texts: dict[str, str]) -> str:
        """texts : {langue: transcription}. Renvoie un statut (utile pour les tests)."""
        now = time.monotonic()
        print("  entendu :", {l: t for l, t in texts.items() if t})

        if self.pending:
            match, expires, env = self.pending
            self.pending = None
            if now < expires:
                words = {strip_accents(w) for t in texts.values() for w in t.lower().split()}
                if words & YES:
                    self.say(execute(match, self.cfg, self.dry_run, env), match.lang)
                    return "executed"
                self.say(TXT[match.lang]["cancel"], match.lang)
                return "cancelled"

        if fileops.pending():
            status = self._answer(texts)
            if status:
                return status

        armed = now < self.armed_until
        rest: dict[str, str] = {}
        woke_lang = None
        for lang, text in texts.items():
            found, remainder = self.split_wake(text)
            if found:
                woke_lang = woke_lang or lang
                rest[lang] = remainder
            elif armed or (now < self.followup_until and self._is_followup(text)):
                rest[lang] = text
        if not rest:
            return "ignored"
        if not any(t.strip() for t in rest.values()):  # "Athena" tout seul
            self.armed_until = now + self.cfg["armed_seconds"]
            self.say(TXT[woke_lang or "fr"]["listening"], woke_lang or "fr")
            return "armed"
        self.armed_until = 0.0
        return self.run_command(rest)

    @staticmethod
    def _is_followup(text: str) -> bool:
        """Sans « Athena », seulement « maintenant … » suivi d'un pronom : le reste est de la conversation."""
        norm = tokenize(text)[1]
        return bool(norm) and norm[0] in ("maintenant", "now") and memory.refer(text) != text

    def _resume(self) -> None:
        """Après la réponse : lance la suite de la phrase composée, sauf si l'action a échoué."""
        if fileops.pending():
            return
        plan, self.queued = self.queued, []
        self.followup_until = time.monotonic() + self.cfg["followup_seconds"]
        if plan and not fileops.STATUS["failed"]:
            self._run_plan(plan)

    def _answer(self, texts: dict[str, str]) -> str | None:
        """Réponse à « Déplacer … ? » ou « Lequel ? » ; None si la phrase n'en est pas une."""
        question = fileops.pending()
        lang = question["lang"]
        replies = [self.split_wake(t) for t in texts.values() if t]
        words = {w for _, t in replies for w in tokenize(t)[1]}
        if words & NO:
            fileops.clear()
            self.say(TXT[lang]["cancel"], lang)
            return "cancelled"
        if question["kind"] == "confirm":
            if words & YES:
                self.say(fileops.confirm(), lang)
                self._resume()
                return "executed"
            fileops.clear()
            self.say(TXT[lang]["cancel"], lang)
            return "cancelled"
        n = next((n for _, t in replies if (n := fileops.spoken_number(t)) is not None), None)
        if n is not None:
            self.say(fileops.choose(n), lang)
            self._resume()
            return "executed"
        if any(woke for woke, _ in replies):   # une autre demande : la question tombe
            fileops.clear()
        return None

    def run_command(self, texts: dict[str, str]) -> str:
        texts = {l: memory.refer(t) for l, t in texts.items()}
        self.queued = []
        fileops.STATUS["failed"] = False
        plan = self.plan_compound(texts)
        if plan:
            return self._run_plan(plan)
        match = self.best_match(texts)
        if not match:
            lang = next(iter(texts), "fr")
            self.say(TXT.get(lang, TXT["fr"])["unknown"], lang)
            return "unknown"
        env = context.gather(self.cfg, self.registry)  # contexte relevé à chaque demande
        print(f"  {env.summary()}")
        print(f"  -> {match.command.id} {match.slots} (score {match.score}, « {match.phrase} »)")
        if match.command.confirm and not self.dry_run:
            self.pending = (match, time.monotonic() + self.cfg["confirm_seconds"], env)
            self.say(TXT[match.lang]["sure"], match.lang)
            return "confirm"
        self.say(execute(match, self.cfg, self.dry_run, env), match.lang)
        if str(match.command.builtin).startswith(("fs_", "file_")):
            self.followup_until = time.monotonic() + self.cfg["followup_seconds"]
        return "executed"

    @staticmethod
    def _opened_browser(m: Match) -> str | None:
        """Navigateur que cette commande vient de lancer ("" : celui par défaut), sinon None."""
        if m.command.builtin == "browser":
            return ""
        return browser.named(str(m.slots.get("app", ""))) if m.command.builtin == "app_open" else None

    def _run_plan(self, plan: list[Match]) -> str:
        """Exécute les commandes dans l'ordre, en relevant le contexte avant chacune (la précédente l'a pu changer)."""
        print(f"  {len(plan)} commandes : " + " puis ".join(m.command.id for m in plan))
        said, just_opened = [], ""
        for i, m in enumerate(plan):
            env = context.gather(self.cfg, self.registry)
            env.just_opened = just_opened          # « ouvre brave et youtube » : youtube dans Brave
            print(f"  {env.summary()}")
            print(f"  -> {m.command.id} {m.slots} (score {m.score}, « {m.phrase} »)")
            said.append(execute(m, self.cfg, self.dry_run, env))
            if fileops.pending():   # une question attend sa réponse : la suite attendra
                self.queued = plan[i + 1:]
                break
            if fileops.STATUS["failed"]:   # « ouvre-le » viserait un autre fichier
                break
            opened = self._opened_browser(m)
            just_opened = opened or just_opened
            if opened is not None and i + 1 < len(plan) and not self.dry_run:
                context.wait_browser(self.cfg, opened)   # sa fenêtre doit exister avant la suite
        self.followup_until = time.monotonic() + self.cfg["followup_seconds"]
        self.say(". ".join(t for t in said if t), plan[-1].lang)
        return "executed"
