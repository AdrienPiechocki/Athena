"""Écoute du micro et transcription hors ligne (Vosk), une reconnaissance par langue."""
from __future__ import annotations

import json
import queue
from pathlib import Path
from typing import Iterator

RATE = 16000


class Listener:
    def __init__(self, models: dict[str, Path], device: int | str | None = None):
        try:
            import sounddevice as sd
            import vosk
        except ImportError as e:  # pragma: no cover
            raise SystemExit(f"Dépendance manquante ({e.name}). Installez : pip install 'athena-voice[voice]'")
        vosk.SetLogLevel(-1)
        self.recs = {l: vosk.KaldiRecognizer(vosk.Model(str(p)), RATE) for l, p in models.items()}
        self.q: queue.Queue[bytes] = queue.Queue()
        self.stream = sd.RawInputStream(samplerate=RATE, blocksize=4000, dtype="int16", channels=1,
                                        device=device, callback=lambda d, *_: self.q.put(bytes(d)))

    def flush(self) -> None:
        """Vide l'audio accumulé (ex. pendant que Athena parlait)."""
        while not self.q.empty():
            self.q.get_nowait()
        for r in self.recs.values():
            r.Reset()

    def __iter__(self) -> Iterator[dict[str, str]]:
        with self.stream:
            while True:
                data = self.q.get()
                ended = [l for l, r in self.recs.items() if r.AcceptWaveform(data)]
                if not ended:
                    continue
                texts = {}
                for l, r in self.recs.items():
                    res = r.Result() if l in ended else r.FinalResult()  # force la fin sur les autres langues
                    texts[l] = json.loads(res).get("text", "")
                if any(texts.values()):
                    yield texts
