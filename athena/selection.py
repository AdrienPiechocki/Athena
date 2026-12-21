"""Le texte sélectionné à la souris ou au clavier (« sélection primaire » de Wayland / X11).

Lu seulement quand une demande en parle. Copier le met dans le presse-papiers SANS envoyer Ctrl+C
(dans un terminal, Ctrl+C interromprait le programme).
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess

# « écris à Thibaut la sélection », « cherche le texte sélectionné » : remplacé par le texte lui-même
NAMED = re.compile(r"\b(?:(?:la|ma|cette) s[ée]lection|le texte s[ée]lectionn[ée]|(?:the|my) selection|the selected text)\b", re.I)
# l'article est souvent retiré de la valeur (« cherche LA sélection » -> « sélection ») : valable si c'est tout ce qu'on dit
BARE = {"sélection", "selection", "texte sélectionné", "selected text"}
# « le texte que tu viens de copier » : le presse-papiers, qui n'est pas forcément la sélection
_DONE = r"(?:(?:tu viens|je viens) de copier|(?:tu as|j['’ ] ?ai) copi[ée])\b"
# « je viens de copier tes photos » est un message ordinaire : il faut « le texte … », « ce que … », ou rien d'autre
COPIED = re.compile(r"(?:\b(?:ce|le|mon) )?\btexte (?:que )?(?:copi[ée]\b|" + _DONE + ")"
                    r"|\bce que " + _DONE +
                    r"|^(?:que )?(?:(?:tu|je) )?(?:viens de copier|as copi[ée])(?=$| (?:à|a|to) )"
                    r"|(?:\b(?:le|mon) )?\bpresse[- ]papiers?\b"
                    r"|\b(?:what (?:you|i) (?:just )?copied|the copied text|the clipboard)\b", re.I)
THIS = {"ça", "ca", "cela", "this", "that"}   # seulement quand c'est TOUT ce qu'on cherche


def get() -> str:
    """Le texte sélectionné ; "" s'il n'y en a pas."""
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        argv = ["wl-paste", "--primary", "--no-newline", "--type", "text"]
    elif shutil.which("xclip"):
        argv = ["xclip", "-o", "-selection", "primary"]
    else:
        return ""
    try:
        r = subprocess.run(argv, capture_output=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""


def pasted() -> str:
    """Le texte du presse-papiers ; "" s'il n'y en a pas."""
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        argv = ["wl-paste", "--no-newline", "--type", "text"]
    elif shutil.which("xclip"):
        argv = ["xclip", "-o", "-selection", "clipboard"]
    else:
        return ""
    try:
        r = subprocess.run(argv, capture_output=True, timeout=3)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return r.stdout.decode("utf-8", "replace").strip() if r.returncode == 0 else ""


def show(text: str) -> None:
    """Fait de `text` la sélection courante : un programme qui sélectionne ne la déclare pas toujours lui-même."""
    wayland = os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy")
    argv = ["wl-copy", "--primary"] if wayland else ["xclip", "-i", "-selection", "primary"]
    try:
        subprocess.run(argv, input=text.encode(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


def copy(text: str) -> bool:
    """Met `text` dans le presse-papiers."""
    wayland = os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy")
    argv = ["wl-copy"] if wayland else ["xclip", "-i", "-selection", "clipboard"]
    try:   # sorties fermées : les deux outils restent en arrière-plan pour servir le presse-papiers
        return subprocess.run(argv, input=text.encode(), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=5).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
