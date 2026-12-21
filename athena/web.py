"""Agir sur la page affichée : « clique sur le premier mail », « descends la page » (extension Firefox, voir webext/)."""
from __future__ import annotations

import json
import os
import re
import shlex
import socket
import sys
import time
import zipfile
from difflib import SequenceMatcher
from importlib import resources
from pathlib import Path

from . import windows, fileops, vocabulary
from .config import data_dir
from .text import STOP, parse_number, strip_accents, tokenize, digits, number_run

HOST = "athena_web"
EXTENSION_ID = "athena@local"
COMPANIONS: dict[str, Path] = {}   # extensions Firefox d'appoint (id -> dossier), ajoutées par vos extensions Athena

KINDS = {
    "mail": ("mail", "mails", "email", "courriel", "message", "messages", "e mail"),
    "result": ("resultat", "result"), "video": ("video",), "article": ("article",),
    "link": ("lien", "link"), "button": ("bouton", "button"), "item": ("element", "item", "ligne"),
    "field": ("champ", "field", "saisie"),
}
# un clic sur l'un de ces mots envoie, détruit ou dépense : confirmation d'abord
RISKY = {"supprimer", "supprime", "delete", "envoyer", "send", "acheter", "buy", "payer", "pay", "commander",
         "order", "confirmer", "confirm", "valider", "publier", "publish", "desabonner", "unsubscribe",
         "vider", "empty", "spam", "corbeille", "trash", "remove", "retirer"}
FILLER = {"e", "sur", "vers", "numero", "number", "celui", "celle", "nomme", "appele", "intitule", "qui", "dit", "from"}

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
    if COMPANIONS:
        request = {**request, "companions": sorted(COMPANIONS)}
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


def video(pause: bool = False, to: int | None = None, by: int | None = None) -> str:
    """Lecture ou pause de la vidéo affichée. Mêmes réponses que `play`, et "none" : aucune vidéo à l'écran."""
    return _playback({"action": "video", "pause": pause, "to": to, "by": by})


def unmute(site: str = "") -> bool:
    """Rétablit le son dans l'onglet et son lecteur ; False sans lecteur (ou sans l'extension à jour)."""
    reply = request({"action": "unmute", "site": site})[1]
    return bool(reply and reply.get("ok"))


def tab_sound(mute: bool, title: str = "", words: list[str] | None = None) -> bool:
    """Couper le son de l'onglet `title`, ou rétablir les onglets coupés que `words` désigne (vide : tous).
    False sans onglet trouvé, ou sans l'extension à jour."""
    reply = request({"action": "sound", "mute": mute, "tab": title, "words": words or []})[1]
    return bool(reply and reply.get("ok"))


def search(query: str, everywhere: bool = False) -> str:
    """Écrit dans la recherche de la page. "ok" ; "none" : pas de champ ; "" : pas d'extension."""
    reply = request({"action": "search", "query": query, "global": everywhere})[1] or {}
    return "ok" if reply.get("ok") else "none" if reply.get("error") == "none" else ""


def texts() -> list[dict] | None:
    """Les textes de l'onglet affiché ; None sans l'extension."""
    path, reply = request({"action": "texts"})
    if not reply or not reply.get("ok"):
        return None
    return [{**x, "host": path} for x in reply.get("blocks", [])]


def select_text(block: dict, index: int, start: int, end: int) -> str:
    """Sélectionne dans la page ; renvoie le texte sélectionné ("" si elle a changé)."""
    reply = _call(block["host"], {"action": "select", "block": index, "start": start, "end": end})
    return str(reply.get("text", "")) if reply and reply.get("ok") else ""


def activity() -> tuple[str, ...]:
    """("writing", "watching") d'après l'onglet affiché ; vide sans l'extension."""
    reply = request({"action": "state"})[1] or {}
    return tuple(name for name in ("writing", "watching") if reply.get(name))


def play() -> str:
    """Lance le lecteur audio de l'onglet affiché. "ok" ; "press" (bouton sélectionné, il faut une vraie touche) ;
    "blocked" (refusé par Firefox) ; "" (pas de lecteur)."""
    state = _playback({"action": "play"})
    return "" if state == "none" else state


def _playback(message: dict) -> str:
    reply = request(message)[1] or {}
    if reply.get("ok"):
        return "ok"
    if reply.get("error") != "blocked":
        return "none" if reply.get("error") == "none" else ""
    return "press" if reply.get("focused") else "blocked"


def navigate(url: str) -> bool:
    """Charge `url` dans l'onglet affiché ; False sans l'extension."""
    reply = request({"action": "navigate", "url": url})[1]
    return bool(reply and reply.get("ok"))


_reported: set[str] = set()


def items() -> list[dict]:
    """[{i, kind, label}] : ce que l'onglet affiché propose ; [] sans l'extension."""
    path, reply = request({"action": "items"})
    error = str(reply.get("detail", "")) if reply else ""
    if error and error not in _reported:   # une fois, avec la vraie raison
        _reported.add(error)
        print(f"  ! page non lue : {error[:120]}")
    return [{**x, "host": path} for x in reply.get("items", [])] if reply else []


def _sound(word: str) -> str:
    return re.sub(r"(?<=\w\w)(?:es|e|s|x)$", "", word)


def likeness(words: list[str], label: str) -> float:
    """À quel point `label` est ce qui a été dit. 3 : tous les mots ; 2,5 : aux terminaisons muettes près ;
    2 : collés (« libre office » = LibreOffice) ;
    0,82 à 1 : ça sonne presque pareil (« next claude ») ; 0 : non."""
    have = digits(tokenize(label)[1])
    if not words or not have or any(w.isdigit() and w not in have for w in words):
        return 0   # « route 20 » ressemble à « Route 201 », mais n'est pas elle
    if all(any(w == h or (len(w) >= 4 and h.startswith(w)) for h in have) for w in words):
        return 3
    if all(any(_sound(w) == _sound(h) for h in have) for w in words):
        return 2.5   # « amie » pour « Amis » : les terminaisons muettes ne s'entendent pas
    said = "".join(words)
    joined = {"".join(have[a:a + n]) for n in range(1, len(words) + 2) for a in range(len(have) - n + 1)}
    if said in joined:
        return 2
    best = max((SequenceMatcher(None, said, j).ratio() for j in joined), default=0)
    return best if len(said) >= 5 and best >= 0.82 else 0


def best_item(words: list[str], found: list[dict], kind: str = "", least: float = 0.8) -> dict | None:
    """L'élément de la page qui ressemble le plus ; à égalité, le texte le plus court (« Répondre » avant « … à tous »)."""
    pool = [x for x in found if x["kind"] == kind] if kind and any(x["kind"] == kind for x in found) else found
    scored = [(likeness(words, x["label"]), -len(x["label"]), -x["i"], x) for x in pool]
    top = max(scored, key=lambda s: s[:3], default=None)
    return top[3] if top and top[0] >= least else None


def _named(words: list[str], found: list[dict], kind: str = "") -> dict | None:
    """`best_item`, les résultats d'une recherche d'abord quand rien d'autre n'est précisé : « le wiki » est
    celui qu'on a cherché, pas la suggestion au libellé plus court."""
    results = [x for x in found if x["kind"] == "result"] if kind in ("", "link") else []
    return best_item(words, results) or best_item(words, found, kind)


def _right_click(host, window: dict, cfg: dict) -> dict | None:
    """Clic droit sur l'élément choisi : la vraie souris si le bureau sait, sinon la touche « menu » (Maj+F10)."""
    at = _call(host, {"action": "point"})
    if not at or not at.get("ok"):
        return at
    if windows.click(window.get("wid"), at["x"], at["y"]):
        return {"ok": True}
    answer = _call(host, {"action": "focus"})
    if answer and answer.get("ok"):
        try:
            windows.window_action_wid("focus", window.get("wid"), False, cfg)
            windows.keys("shift+F10", cfg)
        except windows.WindowError as e:
            print(f"  ! {e.detail}")
            return None
    return answer


def click_item(item: dict, lang: str, cfg: dict | None = None, safe: bool = False, right: dict | None = None) -> str:
    """Clique sur un élément de `items()`. `safe` : un dossier ou une ligne de liste ; sinon un libellé qui envoie,
    supprime ou paie demande confirmation."""
    msgs = MSG[lang]
    fileops.STATUS["failed"] = True

    def click() -> str:
        picked = _call(item["host"], {"action": "pick", "i": item["i"]})
        if not picked or not picked.get("ok"):
            answer = picked
        else:
            answer = _right_click(item["host"], right, cfg) if right else _call(item["host"], {"action": "click"})
        if not answer or not answer.get("ok"):
            fileops.STATUS["failed"] = True
            return msgs["gone" if answer and answer.get("error") == "gone" else "page"]
        fileops.STATUS["failed"] = False
        return msgs["clicked"]

    print(f"  sur la page : {item['label'][:80]}")
    if not safe and not right and item["kind"] == "" and cfg is not None and RISKY & set(tokenize(item["label"])[1]):
        question = msgs["ask"].format(label=item["label"][:50])
        fileops._ask("confirm", lang, float(cfg["confirm_seconds"]), run=click)
        fileops.STATUS["failed"] = False
        return question
    return click()


def field(spoken: str) -> dict | None:
    """Le champ de saisie nommé (sans nom : le premier de la page) ; None s'il n'y est pas."""
    found = [x for x in items() if x["kind"] == "field"]
    if spoken == "chat":   # aucun champ ne s'appelle « tchat » : c'est « Envoyer un message » (Twitch…)
        return next((x for x in found if {"message", "chat", "discuter"} & set(tokenize(x["label"])[1])), None)
    words = [w for w in parse_target(spoken, "field")["words"] if w not in ("texte", "text")]
    return best_item(words, found) if words else next(iter(found), None)


def replace(old: str, new: str, item: dict | None = None) -> str:
    """Remplace un texte dans un champ de la page (`old` vide : tout ; `item` : ce champ-là). "ok" ; "none" : aucun champ
    ne le contient ; "" : pas d'extension (ou pas à jour)."""
    message = {"action": "replace", "old": old, "new": new}
    if item:
        _call(item["host"], {"action": "pick", "i": item["i"]})
        reply = _call(item["host"], {**message, "picked": True}) or {}
    else:
        reply = request(message)[1] or {}
    return "ok" if reply.get("ok") else "none" if reply.get("error") == "none" else ""


def select_field(item: dict) -> None:
    """Dans un champ de recherche : sélectionne l'ancienne recherche, que la frappe remplacera."""
    _call(item["host"], {"action": "selectall"})


def click_file(words: list[str], timeout: float = 8.0) -> str:
    """Clique sur le fichier ou dossier nommé, en laissant à la page le temps de se charger. "ok", "none" ou ""."""
    end = time.monotonic() + timeout
    answered, tries = False, 0
    while True:
        time.sleep(0.6)
        shown = items()
        answered = answered or bool(shown)
        hit = best_item(words, [x for x in shown if x["kind"] == "file"] or shown, least=0.8)
        if hit:
            click_item(hit, "fr", safe=True)
            if not fileops.STATUS["failed"]:
                return "ok"
        if time.monotonic() >= end:
            return "none" if answered else ""
        tries += 1
        if shown and tries > 3:   # la liste n'affiche que les lignes visibles : on descend
            request({"action": "scroll", "to": "down"})


def labels() -> list[str]:
    """Textes des lignes et boutons affichés (expéditeurs…), pour reconnaître les noms."""
    reply = request({"action": "labels"})[1]
    return list(reply.get("labels", [])) if reply else []


_STEPS = {"plus": "+", "avance": "+", "avancer": "+", "moins": "-", "recule": "-", "reculer": "-"}
_STEP_FILLER = {"bouton", "button", "le", "la", "l", "les", "sur", "de", "d", "seconde", "secondes", "seconds"}


def step_button(spoken: str, found: list[dict]) -> dict | None:
    """Le bouton « +15 » ou « -15 » : dit « plus quinze », « avance de quinze secondes »…"""
    words = [w for w in tokenize(spoken)[1] if w not in _STEP_FILLER]
    signs = {_STEPS[w] for w in words if w in _STEPS}   # « le bouton plus, plus quinze » : une seule fois
    number = parse_number([w for w in words if w not in _STEPS])
    if len(signs) != 1 or number is None or any(w not in _STEPS and parse_number([w]) is None and w != "et" for w in words):
        return None
    wanted = f"{signs.pop()}{number}"
    return next((x for x in found if re.sub(r"\s", "", x["label"]).replace("−", "-") == wanted), None)


def parse_target(spoken: str, kind: str = "") -> dict:
    """« premier mail » -> {kind: mail, n: 1} ; « bouton répondre » -> {kind: button, words: [repondre]}."""
    words = [strip_accents(w) for w in fileops._words(spoken)]   # « n f r » -> « nfr »
    # sigle dont le « a » a été avalé : « nfr » désigne ANFR s'il est dans vos noms
    acronyms = {name[1:].lower(): name.lower() for name in vocabulary.read() if name.isupper() and name[0] == "A"}
    words = [acronyms.get(w, w) for w in words]
    # « la zone de texte », « la zone de saisie » : un champ
    spoken_fields = re.search(r"\b(zone|boite) (de )?(texte|saisie)\b|\btext (box|area|input)\b", " ".join(words))
    if spoken_fields and not kind:
        kind = "field"
        words = " ".join(words).replace(spoken_fields.group(0), "").split()
    # un nombre qui suit un nom en fait partie (« route deux cent un ») ; après « le résultat », c'est un rang
    named, i = [], 0
    while i < len(words):
        before = words[i - 1] if i else ""
        run = number_run(words, i) if before and before not in STOP | FILLER | {"dernier", "derniere", "last"} \
            and not any(before in said for said in KINDS.values()) else None
        named.append((str(run[1]), True) if run else (words[i], False))
        i = run[0] if run else i + 1
    n, rest = None, []
    for w, in_name in named:
        found = next((k for k, said in KINDS.items() if w in said), None)
        if in_name:
            rest.append(w)
        elif found and not kind:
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


def run(builtin: str, spoken: str, lang: str, dry: bool, cfg: dict, right: dict | None = None) -> str:
    """`right` : la fenêtre du navigateur, pour un clic droit au lieu d'un clic."""
    msgs = MSG[lang]
    fileops.STATUS["failed"] = True

    def done(said: str) -> str:
        fileops.STATUS["failed"] = False
        return said

    action = builtin.removeprefix("page_")
    if action in ("up", "down", "top", "middle", "bottom", "back"):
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
    if set(tokenize(spoken)[1]) & _STEPS.keys():
        hit = step_button(spoken, items())
        if hit:
            return click_item(hit, lang, cfg, right=right)
    if target["kind"] == "link" and not target["words"] and any(x["kind"] == "result" for x in items()):
        target["kind"] = "result"   # « le troisième lien » d'une recherche : son troisième résultat, pas un menu
    if target["words"] and target["kind"] != "button":   # un nom : rapproché de ce que la page affiche
        hit = _named(target["words"], items(), target["kind"])
        if hit:
            return click_item(hit, lang, cfg, right=right)
    path, reply = request({"action": "find", **target})
    if not reply:
        return msgs["no_ext"]
    if not reply.get("ok"):
        if reply.get("error") != "none":
            return msgs["page"]
        # « le bouton radio-dev » qui est en fait un lien, et entendu « radio d'eve » : le plus ressemblant de la page
        hit = _named(target["words"], items()) if target["kind"] == "button" and target["words"] else None
        return click_item(hit, lang, cfg, right=right) if hit else msgs["none"].format(what=spoken)
    label = reply.get("label", "")
    print(f"  page « {reply.get('title', '')[:40]} » : {label}")

    def click() -> str:
        answer = _right_click(path, right, cfg) if right else _call(path, {"action": "click"})
        if not answer or not answer.get("ok"):
            fileops.STATUS["failed"] = True
            return msgs["gone" if answer and answer.get("error") == "gone" else "page"]
        return done(msgs["clicked"])

    # une ligne de liste (mail, résultat) ne fait que s'ouvrir, même si son sujet dit « supprimer »
    if not right and target["kind"] in ("", "button", "link") and RISKY & set(tokenize(label)[1]):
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
    return _archive(source, data_dir() / "athena-firefox.zip"), source


def companion_archives() -> list[tuple[Path, Path]]:
    """(archive, dossier source) de chaque extension d'appoint."""
    return [(_archive(folder, data_dir() / f"{folder.name}-{name.split('@')[0]}.zip"), folder)
            for name, folder in sorted(COMPANIONS.items()) if folder.is_dir()]


def _archive(source: Path, archive: Path) -> Path:
    archive.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(archive, "w") as z:
        for f in sorted(source.iterdir()):
            z.write(f, f.name)
    return archive
