"""Écoute du micro et transcription hors ligne (Vosk), une reconnaissance par langue."""
from __future__ import annotations

import json
import queue
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable, Iterator

RATE = 16000
BLOCK = 4000          # 0,25 s par bloc
SILENT_MIC = 5        # s sans un bloc du micro : il ne livre plus rien
LATE = 12             # blocs en attente (3 s) : la reconnaissance ne suit pas
ENDLESS = 80          # blocs (20 s) sans silence : la phrase ne se termine pas


class Health:
    """Pourquoi Athena n'entend plus : dit la raison, une fois par épisode."""

    def __init__(self):
        self.said: set[str] = set()
        self.blocks = 0   # depuis la dernière fin de phrase

    def _once(self, key: str, message: str) -> None:
        if key not in self.said:
            self.said.add(key)
            print(f"  ! {message}")

    def no_audio(self) -> None:
        self._once("mic", f"le micro n'envoie plus rien depuis {SILENT_MIC} s")

    def audio(self, waiting: int, partial: Callable[[], str]) -> None:
        self.said.discard("mic")
        self.blocks += 1
        if waiting >= LATE:
            self._once("late", f"reconnaissance en retard de {waiting * BLOCK / RATE:.0f} s")
        elif not waiting:
            self.said.discard("late")
        if self.blocks >= ENDLESS:
            self.blocks = 0
            if text := partial():   # un silence sans paroles n'est pas un problème
                print(f"  ! {ENDLESS * BLOCK // RATE} s sans silence, phrase toujours en cours : « …{text[-80:]} »")

    def ended(self) -> None:
        self.blocks = 0


class Listener:
    def __init__(self, models: dict[str, Path], device: int | str | None = None, guided: dict[str, Path] | None = None):
        try:
            import sounddevice as sd
            import vosk
        except ImportError as e:  # pragma: no cover
            raise SystemExit(f"Dépendance manquante ({e.name}). Installez : pip install 'athena-voice[voice]'")
        vosk.SetLogLevel(-1)
        self.models = {l: vosk.Model(str(p)) for l, p in models.items()}
        self.recs = {l: vosk.KaldiRecognizer(m, RATE) for l, m in self.models.items()}
        # la réécoute veut un petit modèle : les grands n'acceptent pas de liste de phrases
        self.guided = {l: self.models[l] if (p := (guided or {}).get(l, models[l])) == models[l] else vosk.Model(str(p))
                       for l in models}
        self.pool = ThreadPoolExecutor(len(self.recs) or 1)   # une langue par cœur : un grand modèle tient ainsi le direct
        self.audio: deque[bytes] = deque(maxlen=60)   # 15 s : la phrase en cours, pour la réécouter
        # (textes, listener) -> textes corrigés ; voir Engine.refine
        self.refine: Callable[[dict[str, str], "Listener"], dict[str, str]] | None = None
        self.q: queue.Queue[bytes] = queue.Queue()
        self.stream = sd.RawInputStream(samplerate=RATE, blocksize=BLOCK, dtype="int16", channels=1,
                                        device=device, callback=lambda d, *_: self.q.put(bytes(d)))

    def known(self, lang: str, word: str) -> bool:
        return self.guided[lang].vosk_model_find_word(word) >= 0

    def decode(self, lang: str, phrases: list[str]) -> tuple[str, float]:
        """Réécoute la dernière phrase en n'acceptant que `phrases` ; renvoie (texte, confiance moyenne)."""
        import vosk
        vosk.SetLogLevel(-2)   # sans les avertissements « mot absent du vocabulaire »
        r = vosk.KaldiRecognizer(self.guided[lang], RATE, json.dumps(phrases, ensure_ascii=False))
        r.SetWords(True)
        r.AcceptWaveform(b"".join(self.audio))
        res = json.loads(r.FinalResult())
        conf = [w.get("conf", 0.0) for w in res.get("result", [])]
        return res.get("text", ""), sum(conf) / len(conf) if conf else 0.0

    def flush(self) -> None:
        """Vide l'audio accumulé (ex. pendant que Athena parlait)."""
        while not self.q.empty():
            self.q.get_nowait()
        for r in self.recs.values():
            r.Reset()

    def __iter__(self) -> Iterator[dict[str, str]]:
        health = Health()
        first = next(iter(self.recs.values()))
        with self.stream:
            while True:
                try:
                    data = self.q.get(timeout=SILENT_MIC)
                except queue.Empty:
                    health.no_audio()
                    continue
                health.audio(self.q.qsize(), lambda: json.loads(first.PartialResult()).get("partial", ""))
                self.audio.append(data)
                done = self.pool.map(lambda r: r.AcceptWaveform(data), self.recs.values())
                ended = [l for l, yes in zip(self.recs, list(done)) if yes]
                if not ended:
                    continue
                health.ended()
                texts = {}
                for l, r in self.recs.items():
                    res = r.Result() if l in ended else r.FinalResult()  # force la fin sur les autres langues
                    texts[l] = json.loads(res).get("text", "")
                if any(texts.values()):
                    if self.refine:
                        try:
                            texts = self.refine(texts, self)
                        except Exception as e:   # la réécoute est un plus : jamais au prix de la commande
                            print(f"  ! réécoute impossible : {e}")
                    yield texts
                self.audio.clear()
