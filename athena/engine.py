"""Cerveau d'Athena : wakeword -> récupération -> (confirmation) -> exécution."""
from __future__ import annotations

import time
from difflib import SequenceMatcher
from typing import Callable

from . import context
from .commands import Command
from .executor import execute
from .retrieval import Match, Retriever
from .text import strip_accents, tokenize

TXT = {
    "fr": {"listening": "Oui ?", "unknown": "Je n'ai pas compris", "sure": "Êtes-vous sûr ?", "cancel": "Annulé"},
    "en": {"listening": "Yes?", "unknown": "Sorry, I didn't understand", "sure": "Are you sure?", "cancel": "Cancelled"},
}
YES = {"oui", "ouais", "confirme", "yes", "yeah", "confirm", "sure"}
NO = {"non", "annule", "no", "cancel", "stop"}


class Engine:
    def __init__(self, cfg: dict, commands: list[Command], dry_run: bool = False,
                 speaker: Callable[[str, str], None] | None = None):
        self.cfg, self.dry_run, self.speaker = cfg, dry_run, speaker
        self.registry = {c.id: c for c in commands}
        self.retrievers = {l: r for l in cfg["languages"] if (r := Retriever(commands, l))}
        self.wakes = [strip_accents(w.lower()) for w in cfg["wakewords"]]
        self.armed_until = 0.0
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

        armed = now < self.armed_until
        rest: dict[str, str] = {}
        woke_lang = None
        for lang, text in texts.items():
            found, remainder = self.split_wake(text)
            if found:
                woke_lang = woke_lang or lang
                rest[lang] = remainder
            elif armed:
                rest[lang] = text
        if not rest:
            return "ignored"
        if not any(t.strip() for t in rest.values()):  # "Athena" tout seul
            self.armed_until = now + self.cfg["armed_seconds"]
            self.say(TXT[woke_lang or "fr"]["listening"], woke_lang or "fr")
            return "armed"
        self.armed_until = 0.0
        return self.run_command(rest)

    def run_command(self, texts: dict[str, str]) -> str:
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
        return "executed"
