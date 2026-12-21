"""Modèles de reconnaissance vocale Vosk (acoustiques, hors ligne)."""
from __future__ import annotations

import shutil
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from .config import data_dir

URLS = {
    "fr": "https://alphacephei.com/vosk/models/vosk-model-small-fr-0.22.zip",
    "en": "https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip",
}
# bien plus justes pour l'écoute normale, mais sans « réécoute guidée » (graphe figé) : le petit reste nécessaire
LARGE_URLS = {
    "fr": "https://alphacephei.com/vosk/models/vosk-model-fr-0.22.zip",
    "en": "https://alphacephei.com/vosk/models/vosk-model-en-us-0.22.zip",
}


def models_dir() -> Path:
    return data_dir() / "models"


def _installed(lang: str) -> list[Path]:
    d = models_dir()
    hits = (p for p in d.glob("vosk-model*") if f"-{lang}-" in p.name or p.name.endswith(f"-{lang}")) if d.is_dir() else []
    return sorted(hits, key=lambda p: ("-small-" in p.name, p.name))   # un grand modèle d'abord


def find_model(lang: str, cfg: dict) -> Path | None:
    """Le modèle de l'écoute."""
    if cfg.get("models", {}).get(lang):
        return Path(cfg["models"][lang]).expanduser()
    hits = _installed(lang)
    return hits[0] if hits else None


def without_rnnlm(model: Path) -> Path:
    """Le même modèle sans sa relecture neuronale : des liens vers tout le reste (Vosk n'a pas de réglage pour ça)."""
    if not (model / "rnnlm").is_dir():
        return model
    light = models_dir() / ".sans-rnnlm" / model.name
    light.mkdir(parents=True, exist_ok=True)
    for part in model.iterdir():
        link = light / part.name
        if part.name != "rnnlm" and not link.is_symlink():
            link.symlink_to(part.resolve())
    return light


def guided_model(lang: str, cfg: dict) -> Path | None:
    """Le modèle de la réécoute guidée : un petit s'il y en a un, sinon celui de l'écoute."""
    return next((p for p in _installed(lang) if "-small-" in p.name), find_model(lang, cfg))


def download(lang: str, large: bool = False) -> Path:
    url = (LARGE_URLS if large else URLS)[lang]
    models_dir().mkdir(parents=True, exist_ok=True)
    print(f"Téléchargement {url} …", flush=True)
    # sur le disque, à côté : un modèle incomplet ne doit jamais être pris pour un modèle
    with tempfile.TemporaryDirectory(dir=models_dir(), prefix=".partiel-") as tmp:
        archive = Path(tmp) / "modele.zip"
        with urllib.request.urlopen(url) as r, archive.open("wb") as out:
            shutil.copyfileobj(r, out, 1 << 20)
        with zipfile.ZipFile(archive) as z:
            z.extractall(Path(tmp) / "x")
        for folder in (Path(tmp) / "x").iterdir():
            target = models_dir() / folder.name
            if target.exists():
                shutil.rmtree(target)
            folder.rename(target)
    return models_dir() / url.rsplit("/", 1)[1].removesuffix(".zip")
