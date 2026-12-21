"""Pièces jointes : déposer un fichier dans la conversation Discord. Jamais d'envoi.

Discord : le fichier est mis dans le presse-papiers, puis collé (Discord montre un aperçu avant d'envoyer).
"""
from __future__ import annotations

import mimetypes
import shutil
import subprocess
from pathlib import Path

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
