"""Modèles de reconnaissance vocale Vosk (acoustiques, hors ligne)."""
from __future__ import annotations

import io
import urllib.request
import zipfile
from pathlib import Path

from .config import data_dir

URLS = {
    "fr": "https://alphacephei.com/vosk/models/vosk-model-small-fr-0.22.zip",
    "en": "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
}


def models_dir() -> Path:
    return data_dir() / "models"


def find_model(lang: str, cfg: dict) -> Path | None:
    if cfg.get("models", {}).get(lang):
        return Path(cfg["models"][lang]).expanduser()
    d = models_dir()
    hits = sorted(p for p in d.glob("vosk-model*") if f"-{lang}-" in p.name or p.name.endswith(f"-{lang}")) if d.is_dir() else []
    return hits[0] if hits else None


def download(lang: str) -> Path:
    url = URLS[lang]
    print(f"Téléchargement {url} …")
    with urllib.request.urlopen(url) as r:
        data = r.read()
    models_dir().mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(models_dir())
    return find_model(lang, {}) or models_dir()
