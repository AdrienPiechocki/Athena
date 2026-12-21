"""Agir sur la page affichée : « clique sur le premier mail », « descends la page » (extension Firefox, voir webext/)."""
from __future__ import annotations

import json
import os
import shlex
import socket
import sys
import time
import zipfile
from importlib import resources
from pathlib import Path

from . import fileops, vocabulary
from .config import data_dir
from .text import STOP, parse_number, strip_accents, tokenize

HOST = "athena_web"
EXTENSION_ID = "athena@local"

KINDS = {
    "mail": ("mail", "mails", "email", "courriel", "message", "messages", "e mail"),
    "result": ("resultat", "result"), "video": ("video",), "article": ("article",),
    "link": ("lien", "link"), "button": ("bouton", "button"), "item": ("element", "item", "ligne"),
}
# un clic sur l'un de ces mots envoie, détruit ou dépense : confirmation d'abord
RISKY = {"supprimer", "supprime", "delete", "envoyer", "send", "acheter", "buy", "payer", "pay", "commander",
         "order", "confirmer", "confirm", "valider", "publier", "publish", "desabonner", "unsubscribe",
         "vider", "empty", "spam", "corbeille", "trash", "remove", "retirer"}
FILLER = {"e", "sur", "numero", "number", "celui", "celle", "nomme", "appele", "intitule", "qui", "dit", "from"}

MSG = {
    "fr": {"no_ext": "L'extension Athena de Firefox ne répond pas", "page": "Je ne peux pas agir sur cette page",
           "none": "Je ne trouve pas {what} sur cette page", "gone": "La page a changé, redites-le",
           "clicked": "Voilà", "ask": "Cliquer sur « {label} » ?"},
    "en": {"no_ext": "The Athena extension in Firefox is not answering", "page": "I can't act on this page",
           "none": "I can't find {what} on this page", "gone": "The page changed, say it again",
           "clicked": "There you go", "ask": "Click \"{label}\"?"},
}


def socket_dir() -> Path:
    return Path(os.environ.get("XDG_RUNTIME_DIR") or data_dir()) / "athena"


def _call(path: Path, request: dict) -> dict | None:
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(6)
            s.connect(str(path))
            s.sendall(json.dumps(request).encode() + b"\n")
            line = s.makefile("rb").readline()
        return json.loads(line) if line else None
    except ConnectionRefusedError:
        path.unlink(missing_ok=True)   # socket laissé par un navigateur fermé
    except (OSError, ValueError):
        pass
    return None


def request(message: dict) -> tuple[Path | None, dict | None]:
    """Envoie à chaque navigateur équipé ; garde celui dont la fenêtre a le focus, sinon celui qui a trouvé."""
    replies = [(p, r) for p in sorted(socket_dir().glob("web-*.sock")) if (r := _call(p, message))]
    if not replies:
        return None, None
    return max(replies, key=lambda x: (bool(x[1].get("focused")), bool(x[1].get("ok"))))


def activate(url: str, title: str) -> bool:
    """Affiche l'onglet par l'extension ; False si elle n'est pas là ou ne le trouve pas."""
    reply = request({"action": "activate", "url": url, "tab": title})[1]
    return bool(reply and reply.get("ok"))


def play() -> str:
    """Lance le lecteur audio de l'onglet affiché. "ok" ; "press" (bouton sélectionné, il faut une vraie touche) ;
    "blocked" (refusé par Firefox) ; "" (pas de lecteur)."""
    reply = request({"action": "play"})[1] or {}
    if reply.get("ok"):
        return "ok"
    if reply.get("error") != "blocked":
        return ""
    return "press" if reply.get("focused") else "blocked"


def navigate(url: str) -> bool:
    """Charge `url` dans l'onglet affiché ; False sans l'extension."""
    reply = request({"action": "navigate", "url": url})[1]
    return bool(reply and reply.get("ok"))


def click_file(words: list[str], timeout: float = 8.0) -> str:
    """Clique sur le fichier ou dossier nommé, en laissant à la page le temps de se charger. "ok", "none" ou ""."""
    end = time.monotonic() + timeout
    answered, tries = False, 0
    while True:
        time.sleep(0.6)
        path, reply = request({"action": "find", "kind": "file", "n": 1, "words": words})
        answered = answered or bool(reply)
        if reply and reply.get("ok"):
            print(f"  page « {reply.get('title', '')[:40]} » : {reply.get('label', '')}")
            clicked = _call(path, {"action": "click"})
            if clicked and clicked.get("ok"):
                return "ok"
        if time.monotonic() >= end:
            return "none" if answered else ""
        tries += 1
        if reply and tries > 3:   # la liste n'affiche que les lignes visibles : on descend
            request({"action": "scroll", "to": "down"})


def labels() -> list[str]:
    """Textes des lignes et boutons affichés (expéditeurs…), pour reconnaître les noms."""
    reply = request({"action": "labels"})[1]
    return list(reply.get("labels", [])) if reply else []


def parse_target(spoken: str, kind: str = "") -> dict:
    """« premier mail » -> {kind: mail, n: 1} ; « bouton répondre » -> {kind: button, words: [repondre]}."""
    words = [strip_accents(w) for w in fileops._words(spoken)]   # « n f r » -> « nfr »
    # sigle dont le « a » a été avalé : « nfr » désigne ANFR s'il est dans vos noms
    acronyms = {name[1:].lower(): name.lower() for name in vocabulary.read() if name.isupper() and name[0] == "A"}
    words = [acronyms.get(w, w) for w in words]
    n, rest = None, []
    for w in words:
        found = next((k for k, said in KINDS.items() if w in said), None)
        if found and not kind:
            kind = found
        elif w in ("dernier", "derniere", "last"):
            n = -1
        elif w not in ("un", "une") and parse_number([w]) is not None and n is None:
            n = parse_number([w])
        elif w not in STOP and w not in FILLER and not (found and found == kind):
            rest.append(w)
    if kind == "mail" and n == -1:
        n = 1   # « le dernier mail » est le dernier REÇU, en haut de la liste
    return {"kind": kind, "n": n or 1, "words": rest}


def run(builtin: str, spoken: str, lang: str, dry: bool, cfg: dict) -> str:
    msgs = MSG[lang]
    fileops.STATUS["failed"] = True

    def done(said: str) -> str:
        fileops.STATUS["failed"] = False
        return said

    action = builtin.removeprefix("page_")
    if action in ("up", "down", "top", "bottom", "back"):
        message = {"action": "back"} if action == "back" else {"action": "scroll", "to": action}
        if dry:
            print("  [dry-run] page", message)
            return done("")
        _, reply = request(message)
        if not reply:
            return msgs["no_ext"]
        return done("") if reply.get("ok") else msgs["page"]

    target = parse_target(spoken, "mail" if action == "mail" else "")
    if dry:
        print("  [dry-run] page clic", target)
        return done(msgs["clicked"])
    path, reply = request({"action": "find", **target})
    if not reply:
        return msgs["no_ext"]
    if not reply.get("ok"):
        return msgs["none"].format(what=spoken) if reply.get("error") == "none" else msgs["page"]
    label = reply.get("label", "")
    print(f"  page « {reply.get('title', '')[:40]} » : {label}")

    def click() -> str:
        answer = _call(path, {"action": "click"})
        if not answer or not answer.get("ok"):
            fileops.STATUS["failed"] = True
            return msgs["gone" if answer and answer.get("error") == "gone" else "page"]
        return done(msgs["clicked"])

    # une ligne de liste (mail, résultat) ne fait que s'ouvrir, même si son sujet dit « supprimer »
    if target["kind"] in ("", "button", "link") and RISKY & set(tokenize(label)[1]):
        question = msgs["ask"].format(label=label[:50])
        fileops._ask("confirm", lang, float(cfg["confirm_seconds"]), run=click)
        return done(question)
    return click()


# -- installation --------------------------------------------------------------
def install() -> tuple[Path, Path]:
    """Déclare l'hôte à Firefox et fabrique l'archive de l'extension. Renvoie (archive, dossier source)."""
    data_dir().mkdir(parents=True, exist_ok=True)
    launcher = data_dir() / "athena-web-host"
    package = Path(__file__).resolve().parent.parent
    launcher.write_text(f"#!/bin/sh\nPYTHONPATH={shlex.quote(str(package))} exec {shlex.quote(sys.executable)} -m athena.webhost\n")
    launcher.chmod(0o700)
    hosts = Path.home() / ".mozilla/native-messaging-hosts"
    hosts.mkdir(parents=True, exist_ok=True)
    (hosts / f"{HOST}.json").write_text(json.dumps(
        {"name": HOST, "description": "Athena", "path": str(launcher), "type": "stdio",
         "allowed_extensions": [EXTENSION_ID]}, indent=2))
    source = Path(str(resources.files("athena").joinpath("webext")))
    archive = data_dir() / "athena-firefox.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for f in sorted(source.iterdir()):
            z.write(f, f.name)
    return archive, source
