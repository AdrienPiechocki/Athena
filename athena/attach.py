"""Pièces jointes : ce qui ne dépend d'aucun service. Le dépôt du fichier est le travail d'une extension. Jamais d'envoi."""
from __future__ import annotations

import mimetypes
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import context, situation, windows

_TO_MAIL = re.compile(r"\s*\b(?:au|dans (?:le|mon)|to the) (?:e-?mail|mail|courriel|brouillon)$", re.I)
_TO_CHAT = re.compile(r"\s*\b(?:(?:au|dans le|to the) message|(?:à|dans) la conversation)$", re.I)
_AS_ATTACHMENT = re.compile(r"\s*\b(?:en|comme) pi[èe]ce[ -]jointe$|\s*\bas an attachment$", re.I)


# « le fichier sélectionné » : celui de l'explorateur de fichiers, pas un fichier qui s'appellerait « sélectionné »
SELECTED = re.compile(r"\b(?:(?:le|la|les|mon|ma|mes|ce) )?(?:fichiers?|documents?|photos?|images?|vid[ée]os?|pdf) "
                      r"(?:s[ée]lectionn[ée]e?s?|copi[ée]e?s?|que (?:tu viens|je viens) de copier)\b|\b(?:(?:the|my) )?(?:selected|copied) (?:files?|documents?|pictures?)\b", re.I)
# « le fichier copié » : celui qu'on vient de copier, même si la sélection a changé depuis
COPIED = re.compile(r"copi|copied", re.I)
# devant l'explorateur, « ce fichier » (ou « le fichier », sans nom) est celui qui est sélectionné
# seulement après un de ces verbes : « ouvre ce fichier » garde son sens (le dernier fichier manipulé)
_THIS = re.compile(r"\b(?P<verb>copie|duplique|d[ée]place|transf[èe]re|renomme|supprime|jette|mets|joins|attache|ajoute|envoie|"
                   r"copy|move|rename|delete|trash|attach|send) (?:(?:ce|cet|cette) (?:fichier|document|photo|image|vid[ée]o|pdf)\b|"
                   r"this (?:file|document)\b|(?:le|the) (?:fichier|file)(?=$| (?:et|puis|vers|dans|and|then|to|into)\b))", re.I)


def pointed(text: str, env) -> str:
    if not env or env.active_app not in situation.APPS["files"]:
        return text

    def said(m):
        english = m["verb"].lower() in ("copy", "move", "rename", "delete", "trash", "attach", "send")
        return f"{m['verb']} " + ("the selected file" if english else "le fichier sélectionné")

    return _THIS.sub(said, text)


_YOU = r"(?:(?:je (?:veux|voudrais) que )?tu (?:peux )?)?"
_TO = r"(?: (?P<place>(?:sur|dans) \w+))? (?:à|a) (?P<name>[\w' -]+?)$"   # « à X sur … » ou « sur … à X »
_IT = re.compile("^" + _YOU + r"(?:l['’ ] ?envo(?:ie|ies|yer)|envoies?[- ](?:le|la|les))" + _TO, re.I)
# après « copie ce fichier », le pronom se perd souvent : « et envoie-le » est entendu « est envoyé »
_COPY_HEAD = r"^(?P<head>.*?(?:" + SELECTED.pattern + r").*?) (?:et|est|puis) " + _YOU
_COPY_THEN_IT = re.compile(_COPY_HEAD + r"(?:l['’ ] ?)?envo(?:ie|ies|yer|yé|yez)(?:[- ](?:le|la|les))?" + _TO, re.I)
# « envoie-le à » entendu « en voleur », « envolée », « en voilà » : le « à » disparaît, le lieu doit alors être dit
_COPY_THEN_GARBLED = re.compile(_COPY_HEAD + r"en(?:v\w+| v\w+)(?: (?:à|a))? (?P<name>[\w' -]+?) "
                                r"(?P<place>(?:sur|dans) \w+)$", re.I)
_held = float("-inf")   # quand un fichier sélectionné a été copié : « envoie-le à X » le désigne alors
HOLD = 120.0


def holding() -> bool:
    return time.monotonic() - _held < HOLD


def hold() -> None:
    global _held
    _held = time.monotonic()


def pronoun(text: str) -> str:
    """« envoie-le à X » après avoir copié un fichier : le joindre. Sinon le texte tel quel."""
    found, head = _COPY_THEN_IT.search(text) or _COPY_THEN_GARBLED.search(text), ""
    if found:
        head = found["head"] + " puis "
    elif holding():
        found = _IT.search(text)
    if not found:
        return text
    return f"{head}joins cela à {found['name']}" + (f" {found['place']}" if found["place"] else "")


def clipboard_files() -> list[Path]:
    """Les fichiers du presse-papiers ; [] s'il n'en contient pas."""
    if not shutil.which("wl-paste"):
        return []
    try:
        out = subprocess.run(["wl-paste", "--type", "text/uri-list"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [Path(unquote(urlsplit(x.strip()).path)) for x in out.splitlines() if x.startswith("file://")]


def selected(cfg: dict, dry: bool, env) -> list[Path]:
    """Copie (Ctrl+C) ce qui est sélectionné dans l'explorateur de fichiers et le renvoie."""
    apps = situation.APPS["files"]
    wins = ([env.active] if env.active else []) + env.windows if env else []
    win = next((w for w in wins if context.app_key(w) in apps), None)
    if not win:
        return []
    windows.window_action_wid("focus", win["wid"], dry, cfg)
    if not dry:
        # vidé d'abord : sans sélection, on ne doit pas reprendre un fichier copié auparavant
        subprocess.run(["wl-copy", "--clear"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        time.sleep(0.3)
    windows.keys("ctrl+c", cfg, dry)
    for _ in range(10):
        if found := clipboard_files():
            return found
        time.sleep(0 if dry else 0.1)
    return []


def destination(spoken: str, phrase: str) -> tuple[str, bool, bool]:
    """(fichier dit, « au mail », « dans la conversation ») ; le lieu peut être dans la phrase ou dans la valeur."""
    spoken = _AS_ATTACHMENT.sub("", spoken.strip())
    to_mail = bool(_TO_MAIL.search(spoken) or _TO_MAIL.search(phrase))
    there = windows.without_place(spoken)
    to_chat = there != spoken or windows.without_place(phrase) != phrase
    to_chat = to_chat or bool(_TO_CHAT.search(there) or _TO_CHAT.search(phrase))
    return _AS_ATTACHMENT.sub("", _TO_CHAT.sub("", _TO_MAIL.sub("", there))), to_mail, to_chat


def readable_by(path: Path, apps) -> Path:
    """Un Flatpak ne voit que certains dossiers : le fichier lui arriverait vide. On le lui prête par le portail."""
    if not apps or not shutil.which("flatpak"):
        return path
    try:
        running = subprocess.run(["flatpak", "ps", "--columns=application"], capture_output=True, text=True, timeout=5)
        app = next((x for x in running.stdout.split() if x.split(".")[-1].lower() in apps), None)
        if not app:
            return path
        lent = subprocess.run(["flatpak", "document-export", "--transient", f"--app={app}", str(path.resolve())],
                              capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return path
    return Path(lent.stdout.strip()) if lent.returncode == 0 and lent.stdout.strip() else path


def to_clipboard(path: Path, apps=()) -> bool:
    """Une image est copiée telle quelle ; un autre fichier, comme le ferait un explorateur de fichiers,
    lisible par `apps`, là où l'on va coller."""
    if not shutil.which("wl-copy"):
        return False
    kind = mimetypes.guess_type(path.name)[0] or ""
    if kind in ("image/png", "image/jpeg", "image/gif", "image/webp"):
        data = path.read_bytes()
    else:
        kind, data = "text/uri-list", (readable_by(path, apps).resolve().as_uri() + "\r\n").encode()
    try:
        return subprocess.run(["wl-copy", "--type", kind], input=data, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False
