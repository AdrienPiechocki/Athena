"""Retour vocal via un synthétiseur système (espeak-ng, spd-say…)."""
from __future__ import annotations

import shutil
import subprocess


def speak(text: str, lang: str) -> None:
    if not text:
        return
    for prog, args in (("espeak-ng", ["-v", lang]), ("espeak", ["-v", lang]), ("spd-say", ["-l", lang, "-w"])):
        if shutil.which(prog):
            subprocess.run([prog, *args, text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30)
            return
