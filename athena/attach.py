"""Pièces jointes : ce qui ne dépend d'aucun service. Le dépôt du fichier est le travail d'une extension. Jamais d'envoi."""
from __future__ import annotations

import mimetypes
import re
import shutil
import subprocess
from pathlib import Path

from . import windows

_TO_MAIL = re.compile(r"\s*\b(?:au|dans (?:le|mon)|to the) (?:e-?mail|mail|courriel|brouillon)$", re.I)
_TO_CHAT = re.compile(r"\s*\b(?:(?:au|dans le|to the) message|(?:à|dans) la conversation)$", re.I)
_AS_ATTACHMENT = re.compile(r"\s*\b(?:en|comme) pi[èe]ce[ -]jointe$|\s*\bas an attachment$", re.I)


def destination(spoken: str, phrase: str) -> tuple[str, bool, bool]:
    """(fichier dit, « au mail », « dans la conversation ») ; le lieu peut être dans la phrase ou dans la valeur."""
    spoken = _AS_ATTACHMENT.sub("", spoken.strip())
    to_mail = bool(_TO_MAIL.search(spoken) or _TO_MAIL.search(phrase))
    there = windows.without_place(spoken)
    to_chat = there != spoken or windows.without_place(phrase) != phrase
    to_chat = to_chat or bool(_TO_CHAT.search(there) or _TO_CHAT.search(phrase))
    return _AS_ATTACHMENT.sub("", _TO_CHAT.sub("", _TO_MAIL.sub("", there))), to_mail, to_chat


def to_clipboard(path: Path) -> bool:
    """Une image est copiée telle quelle ; un autre fichier, comme le ferait un explorateur de fichiers."""
    if not shutil.which("wl-copy"):
        return False
    kind = mimetypes.guess_type(path.name)[0] or ""
    if kind in ("image/png", "image/jpeg", "image/gif", "image/webp"):
        data = path.read_bytes()
    else:
        kind, data = "text/uri-list", (path.resolve().as_uri() + "\r\n").encode()
    try:
        return subprocess.run(["wl-copy", "--type", kind], input=data, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
