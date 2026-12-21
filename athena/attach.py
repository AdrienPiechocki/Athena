"""Pièces jointes : déposer un fichier dans le brouillon Proton ou dans la conversation Discord. Jamais d'envoi.

Proton : l'extension Firefox remplit le champ « joindre » du brouillon (le fichier passe par morceaux).
Discord : le fichier est mis dans le presse-papiers, puis collé (Discord montre un aperçu avant d'envoyer).
"""
from __future__ import annotations

import base64
import mimetypes
import shutil
import subprocess
import time
from pathlib import Path

from . import web

MAX_SIZE = 25 * 1024 * 1024   # limite de Proton
CHUNK = 450 * 1024            # un message vers l'extension est limité à 1 Mo


def to_mail(path: Path, wait: float = 12.0) -> str:
    """"ok" ; "none" : pas de brouillon ouvert ; "" : l'extension ne répond pas."""
    end = time.monotonic() + wait
    while True:   # le brouillon qu'on vient de demander met quelques secondes à s'ouvrir
        host, reply = web.request({"action": "attach", "op": "ready"})
        if reply and reply.get("ok"):
            break
        if time.monotonic() >= end:
            return "none" if reply and reply.get("error") == "none" else ""
        time.sleep(0.5)
    data = path.read_bytes()
    kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    for at in range(0, max(len(data), 1), CHUNK):
        message = {"action": "attach", "op": "chunk", "first": at == 0, "last": at + CHUNK >= len(data),
                   "name": path.name, "type": kind, "data": base64.b64encode(data[at:at + CHUNK]).decode()}
        reply = web._call(host, message)
        if not reply or not reply.get("ok"):
            return "none" if reply and reply.get("error") == "none" else ""
    return "ok"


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
