"""Volume d'un flux audio en cours (une vidéo, un live, une application), via pactl (PulseAudio / PipeWire)."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from difflib import SequenceMatcher

from . import browser
from .text import STOP, tokenize
from .windows import expand_targets

# « la vidéo », « le stream en cours » : ce qui joue, sans nommer d'application
GENERIC = {"video", "videos", "stream", "streams", "strim", "live", "direct", "flux", "diffusion", "film", "lecture"}
_FILLER = {"cours", "train", "actuel", "actuelle", "current", "playing"}


def streams() -> list[dict]:
    if not shutil.which("pactl"):
        return []
    env = {k: v for k, v in os.environ.items() if k != "LC_ALL"} | {"LC_NUMERIC": "C"}  # JSON : point décimal
    try:
        r = subprocess.run(["pactl", "-f", "json", "list", "sink-inputs"], capture_output=True, text=True,
                           timeout=5, env=env)
        raw = json.loads(r.stdout) if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []
    out = []
    for s in raw:
        p = s.get("properties", {})
        out.append({"index": s.get("index"), "playing": not s.get("corked"),
                    "app": p.get("application.name", ""), "binary": p.get("application.process.binary", ""),
                    "title": p.get("media.name", "")})
    return out


def _words(*texts: str) -> set[str]:
    return {w for t in texts for w in tokenize(t)[1]}


def select(spoken: str, found: list[dict], cfg: dict, active_title: str = "") -> list[dict]:
    """Les flux désignés par « la vidéo », « firefox », « twitch »… (liste vide : aucun).

    Générique : ce qui joue dans un navigateur (l'onglet affiché d'abord), sinon tout ce qui joue,
    hors applications de `audio_ignore` (un jeu qui a son propre son, par exemple).
    """
    words = [w for w in tokenize(spoken)[1] if w not in STOP and w not in _FILLER]
    named = [w for w in words if w not in GENERIC]
    if named:   # par nom d'application ou titre du média
        targets = {w for t in expand_targets(" ".join(named), cfg) for w in tokenize(t)[1]}
        def matches(s: dict) -> bool:
            have = _words(s["app"], s["binary"], s["title"])
            return any(SequenceMatcher(None, t, h).ratio() >= 0.85 for t in targets for h in have)
        hits = [s for s in found if matches(s)]
        squashed = "".join(named)   # « jimmy boy » : la chaîne « JimmyBoyyy » s'écrit en un mot
        if not hits and len(squashed) >= 5:
            hits = [s for s in found if squashed in "".join(tokenize(s["title"])[1])]
        return hits
    ignored = {str(x).lower() for x in cfg.get("audio_ignore") or []}
    live = [s for s in found if s["playing"] and s["app"].lower() not in ignored]
    in_browser = [s for s in live if browser.identify(s["binary"]) or browser.identify(s["app"])]
    shown = [s for s in in_browser if s["title"] and active_title.startswith(s["title"])]
    return shown or in_browser or live


def apply(action: str, found: list[dict], level: int = 0, dry: bool = False) -> bool:
    """action : set | up | down | mute (bascule) | unmute."""
    value = {"set": f"{level}%", "up": "+10%", "down": "-10%"}.get(action)
    ok = True
    for s in found:
        i = str(s["index"])
        cmds = [["pactl", "set-sink-input-mute", i, "toggle"]] if action == "mute" else \
               [] if action == "unmute" else [["pactl", "set-sink-input-volume", i, value]]
        if action in ("set", "up", "unmute"):   # régler le volume lève le mode muet
            cmds.insert(0, ["pactl", "set-sink-input-mute", i, "0"])
        for argv in cmds:
            if dry:
                print("  [dry-run]", argv, f"# {s['app']} : {s['title']}")
            else:
                ok &= subprocess.run(argv, capture_output=True, timeout=5).returncode == 0
    return ok
