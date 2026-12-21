"""Cliquer dans une application de bureau (« va dans l'onglet Succès » devant Ludodex), par l'accessibilité."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

from . import fileops, web, windows
from .text import STOP, tokenize

HELPER = Path(__file__).with_name("appui_helper.py")
TYPES = {"bouton", "onglet", "lien", "menu", "button", "tab", "link"}
TERMINALS = {"konsole", "kitty", "alacritty", "foot", "wezterm", "ghostty", "terminal", "ptyxis"}
MSG = {
    "fr": {"done": "Voilà", "none": "Je ne trouve pas {what} dans {app}",
           "closed": "Je ne peux pas lire les boutons de {app} : fermez-la et rouvrez-la",
           "no_right": "Pas de clic droit ici : CyberRealm doit être reconstruit puis relancé"},
    "en": {"done": "There you go", "none": "I can't find {what} in {app}",
           "closed": "I can't read the buttons of {app}: close it and open it again",
           "no_right": "No right click here: CyberRealm needs to be rebuilt and restarted"},
}


def _bus() -> str:
    r = subprocess.run(["busctl", "--user", "call", "org.a11y.Bus", "/org/a11y/bus", "org.a11y.Bus", "GetAddress"],
                       capture_output=True, text=True, timeout=5)
    return r.stdout.split('"')[1] if r.returncode == 0 and '"' in r.stdout else ""


def start_registry() -> bool:
    """Le registre d'accessibilité, sans lequel les applications ne se déclarent pas (il ne démarre pas toujours seul).
    À lancer AVANT elles."""
    try:
        address = _bus()
        if not address:
            return False
        owned = subprocess.run(["busctl", f"--address={address}", "call", "org.freedesktop.DBus", "/org/freedesktop/DBus",
                                "org.freedesktop.DBus", "NameHasOwner", "s", "org.a11y.atspi.Registry"],
                               capture_output=True, text=True, timeout=5)
        if "true" in owned.stdout:
            return True
        daemon = next((p for p in ("/usr/lib/at-spi2-registryd", "/usr/libexec/at-spi2-registryd",
                                   "/usr/lib/at-spi2-core/at-spi2-registryd") if Path(p).exists()), None)
        if not daemon:
            return False
        subprocess.Popen([daemon], env={**os.environ, "AT_SPI_BUS_ADDRESS": address}, stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _keys() -> list[str]:
    """La commande qui envoie une touche nommée à la fenêtre qui a le clavier."""
    if windows.cyberrealm_available():
        return ["cyberrealm-exec", "key"]
    return ["wtype", "-k"] if os.environ.get("WAYLAND_DISPLAY") else ["xdotool", "key"]


def _helper(*args: str, timeout: float = 10) -> str:
    python = "/usr/bin/python3" if Path("/usr/bin/python3").exists() else shutil.which("python3")
    try:
        return subprocess.run([python, "-I", str(HELPER), *args], capture_output=True, text=True, timeout=timeout).stdout.strip()
    except (OSError, subprocess.SubprocessError, TypeError):
        return ""


def items(window: dict, app: str) -> list[dict]:
    start_registry()
    try:
        return [{**x, "kind": ""} for x in json.loads(_helper("list", str(window.get("title", "")), app) or "[]")]
    except ValueError:
        return []


def texts(window: dict, app: str) -> list[dict]:
    start_registry()
    try:
        return json.loads(_helper("texts", str(window.get("title", "")), app) or "[]")
    except ValueError:
        return []


def select_text(window: dict, app: str, index: int, start: int, end: int, expected: str) -> bool:
    return _helper("select", str(window.get("title", "")), app, str(index), str(start), str(end), expected) == "ok"


def find(spoken: str, found: list[dict]) -> dict | None:
    """« le bouton succès de l'ue de dax » : le nom, avec ou sans la fin « de <application> » (souvent écorchée)."""
    norm = tokenize(spoken)[1]
    words = [w for w in norm if w not in STOP and w not in TYPES]
    cut = next((i for i, w in enumerate(norm) if i and w in ("de", "dans", "sur", "in")
                and any(x not in STOP and x not in TYPES for x in norm[:i])), None)
    for candidate in (words, [w for w in norm[:cut] if w not in STOP and w not in TYPES] if cut else []):
        hit = web.best_item(candidate, found) if candidate else None
        if hit:
            return hit
    return None


def click(window: dict, app: str, spoken: str, lang: str, cfg: dict, dry: bool, strict: bool = True,
          right: bool = False) -> str | None:
    """Clique dans l'application. None : rien à y faire, laisser la page web ou les onglets répondre."""
    if dry:
        print("  [dry-run] application", app, ":", spoken)
        return MSG[lang]["done"] if strict else None
    found = items(window, app)
    name = app[:1].upper() + app[1:]
    hit = find(spoken, found)
    if not hit:
        if not strict or (not found and app in TERMINALS):
            return None
        fileops.STATUS["failed"] = True
        return MSG[lang]["none" if found else "closed"].format(what=spoken, app=name)

    if right:   # un menu ou une bascule : rien d'irréversible, pas de confirmation
        print(f"  clic droit dans {name} : {hit['label'][:80]}")
        ok = bool(hit.get("at")) and windows.click(window.get("wid"), *hit["at"])
        fileops.STATUS["failed"] = not ok
        return MSG[lang]["done" if ok else "no_right"]

    def press() -> str:
        target = (str(window.get("title", "")), app, str(hit["i"]), hit["label"])
        if hit.get("row"):   # ligne de liste (collection) : au clavier
            ok = _helper("press", *target, *_keys(), timeout=30) == "ok"
        else:
            ok = _helper("click", *target) == "ok"
        fileops.STATUS["failed"] = not ok
        return MSG[lang]["done"] if ok else MSG[lang]["none"].format(what=spoken, app=name)

    print(f"  dans {name} : {hit['label'][:80]}")
    fileops.STATUS["failed"] = False
    if web.RISKY & set(tokenize(hit["label"])[1]):
        fileops._ask("confirm", lang, float(cfg["confirm_seconds"]), run=press)
        return web.MSG[lang]["ask"].format(label=hit["label"][:50])
    return press()
