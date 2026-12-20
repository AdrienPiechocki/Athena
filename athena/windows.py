"""Interaction avec les fenêtres : focus + envoi de touches / texte.

Backends détectés automatiquement :
  focus : window_focus_cmd (config) > wlrctl > swaymsg > hyprctl > xdotool > wmctrl
  saisie: wtype > ydotool > xdotool
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
from difflib import SequenceMatcher

from .text import strip_accents


class WindowError(Exception):
    """code : no_focus (aucun outil/fenêtre introuvable) | no_input (aucun outil de saisie)."""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code, self.detail = code, detail


def _run(argv: list[str], dry: bool) -> int:
    if dry:
        print("  [dry-run]", argv)
        return 0
    return subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10).returncode


# -- CyberRealm (IPC via cyberrealm-exec) -----------------------------------
def cyberrealm_available() -> bool:
    sock = os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), "cyberrealm-0")
    return bool(shutil.which("cyberrealm-exec")) and os.path.exists(sock)


def expand_targets(spoken: str, cfg: dict) -> list[str]:
    """Nom dit -> app_id candidats : alias (flou) puis le mot lui-même et son segment final."""
    norm = lambda x: re.sub(r"\W+", "", strip_accents(x.lower()))
    q, out = norm(spoken), []
    for key, vals in (cfg.get("window_aliases") or {}).items():
        if SequenceMatcher(None, q, norm(key)).ratio() >= 0.8:
            out += vals
    out += [spoken.lower(), spoken.lower().split(".")[-1]]
    return list(dict.fromkeys(out))


def cyberrealm_windows() -> list[dict]:
    try:
        r = subprocess.run(["cyberrealm-exec", "windows"], capture_output=True, text=True, timeout=8)
        return json.loads(r.stdout) if r.returncode == 0 else []
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def cyberrealm_focus_id() -> int | None:
    """Id de la fenêtre qui a le focus, si le mode focus est actif (sinon None : on est « dans la pièce »)."""
    try:
        r = subprocess.run(["cyberrealm-exec", "focus-mode"], capture_output=True, text=True, timeout=8)
        d = json.loads(r.stdout) if r.returncode == 0 else {}
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return d.get("window_id") if d.get("active") and d.get("window_id", -1) >= 0 else None


def match_window(wins: list[dict], targets: list[str], fuzzy: bool = True) -> dict | None:
    """Première fenêtre dont l'app_id correspond à l'une des cibles (ordre des cibles)."""
    for t in targets:
        t = t.lower()
        for w in wins:
            app = str(w.get("app_id", "")).lower()
            if app == t or app.split(".")[-1] == t.split(".")[-1]:
                return w
    if fuzzy:  # 2e passage : approximatif (erreurs de transcription)
        for t in targets:
            t = t.lower().split(".")[-1]
            for w in wins:
                app = str(w.get("app_id", "")).lower().split(".")[-1]
                if len(t) >= 4 and SequenceMatcher(None, t, app).ratio() >= 0.85:
                    return w
    return None


def cyberrealm_find(targets: list[str]) -> dict | None:
    return match_window(cyberrealm_windows(), targets)


def window_action_wid(action: str, wid: int, dry: bool = False) -> None:
    """focus | close | pin | hide sur une fenêtre CyberRealm connue par son id."""
    if not cyberrealm_available():
        raise WindowError("no_focus", f"'{action}' nécessite CyberRealm")
    if _run(["cyberrealm-exec", action, str(wid)], dry):
        raise WindowError("no_focus", f"cyberrealm-exec {action} a échoué")


def window_action(action: str, targets: list[str], cfg: dict, dry: bool = False) -> None:
    """close | pin | hide | focus sur une fenêtre (CyberRealm uniquement)."""
    if not cyberrealm_available():
        raise WindowError("no_focus", f"'{action}' nécessite CyberRealm")
    w = cyberrealm_find(targets)
    if not w:
        raise WindowError("no_focus", f"fenêtre introuvable : {', '.join(targets)}")
    if _run(["cyberrealm-exec", action, str(w["wid"])], dry):
        raise WindowError("no_focus", f"cyberrealm-exec {action} a échoué")


def _cyberrealm_input(kind: str, arg: str, dry: bool) -> bool:
    """Envoie une touche/du texte par l'IPC CyberRealm (`cyberrealm-exec key|type`).

    True si envoyé ; False si le jeu ne connaît pas encore la commande (repli sur wtype/ydotool).
    """
    argv = ["cyberrealm-exec", kind, arg]
    if dry:
        print("  [dry-run]", argv)
        return True
    r = subprocess.run(argv, capture_output=True, text=True, timeout=10)
    if r.returncode == 0:
        return True
    if "unknown command" in r.stderr:
        return False
    raise WindowError("no_input", r.stderr.strip() or "cyberrealm-exec a échoué")


# -- focus -----------------------------------------------------------------
def focus(targets: list[str], cfg: dict, dry: bool = False) -> None:
    """Donne le focus à la première fenêtre dont l'app_id/classe correspond."""
    custom = cfg.get("window_focus_cmd")
    if not custom and cyberrealm_available():
        return window_action("focus", targets, cfg, dry)
    for t in targets:
        if custom:
            argv = [a.replace("{app}", t) for a in custom]
        elif shutil.which("wlrctl"):
            argv = ["wlrctl", "toplevel", "focus", f"app_id:{t}"]
        elif shutil.which("swaymsg"):
            argv = ["swaymsg", f'[app_id="(?i)^{re.escape(t)}$"] focus']
        elif shutil.which("hyprctl"):
            argv = ["hyprctl", "dispatch", "focuswindow", f"class:(?i)^{re.escape(t)}$"]
        elif shutil.which("xdotool"):
            argv = ["xdotool", "search", "--onlyvisible", "--class", t, "windowactivate"]
        elif shutil.which("wmctrl"):
            argv = ["wmctrl", "-x", "-a", t]
        else:
            raise WindowError("no_focus", "aucun outil de focus (installez wlrctl, ou définissez window_focus_cmd)")
        if _run(argv, dry) == 0:
            return
    raise WindowError("no_focus", f"fenêtre introuvable : {', '.join(targets)}")


# -- saisie ----------------------------------------------------------------
MODS = {"ctrl": "ctrl", "control": "ctrl", "shift": "shift", "alt": "alt", "super": "super", "meta": "super"}
KEYSYM = {"enter": "Return", "return": "Return", "esc": "Escape", "escape": "Escape", "tab": "Tab",
          "space": "space", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
          "pageup": "Prior", "pagedown": "Next", "home": "Home", "end": "End",
          "backspace": "BackSpace", "delete": "Delete"}
EVDEV_MOD = {"ctrl": 29, "shift": 42, "alt": 56, "super": 125}
EVDEV = {"esc": 1, "backspace": 14, "tab": 15, "enter": 28, "return": 28, "space": 57, "home": 102, "up": 103,
         "pageup": 104, "left": 105, "right": 106, "end": 107, "down": 108, "pagedown": 109, "delete": 111,
         "f11": 87, "f12": 88}
EVDEV.update({c: 2 + i for i, c in enumerate("1234567890")})
EVDEV.update({c: 16 + i for i, c in enumerate("qwertyuiop")})
EVDEV.update({c: 30 + i for i, c in enumerate("asdfghjkl")})
EVDEV.update({c: 44 + i for i, c in enumerate("zxcvbnm")})
EVDEV.update({f"f{i}": 58 + i for i in range(1, 11)})


def parse_combo(combo: str) -> tuple[list[str], str]:
    """'ctrl+shift+Tab' -> (['ctrl','shift'], 'tab')."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    mods = [MODS[p] for p in parts[:-1]]
    if any(p not in MODS for p in parts[:-1]) and not mods:
        raise ValueError(combo)
    return mods, parts[-1]


def keys(combo: str, cfg: dict, dry: bool = False) -> None:
    mods, key = parse_combo(combo)
    if cyberrealm_available() and _cyberrealm_input("key", combo, dry):
        return
    if shutil.which("wtype"):
        sym = KEYSYM.get(key, key.upper() if re.fullmatch(r"f\d+", key) else key)
        argv = ["wtype"]
        for m in mods:
            argv += ["-M", "logo" if m == "super" else m]
        argv += ["-k", sym]
        for m in reversed(mods):
            argv += ["-m", "logo" if m == "super" else m]
    elif shutil.which("ydotool"):
        codes = [EVDEV_MOD[m] for m in mods] + [EVDEV[key]]
        argv = ["ydotool", "key", *[f"{c}:1" for c in codes], *[f"{c}:0" for c in reversed(codes)]]
    elif shutil.which("xdotool"):
        sym = KEYSYM.get(key, key.upper() if re.fullmatch(r"f\d+", key) else key)
        argv = ["xdotool", "key", "+".join(mods + [sym])]
    else:
        raise WindowError("no_input", "aucun outil de saisie (installez wtype ou ydotool)")
    _run(argv, dry)


def type_text(text: str, cfg: dict, dry: bool = False) -> None:
    if cyberrealm_available() and _cyberrealm_input("type", text, dry):
        return
    if shutil.which("wtype"):
        argv = ["wtype", "--", text]
    elif shutil.which("ydotool"):
        argv = ["ydotool", "type", "--", text]
    elif shutil.which("xdotool"):
        argv = ["xdotool", "type", "--delay", "25", "--", text]
    else:
        raise WindowError("no_input", "aucun outil de saisie (installez wtype ou ydotool)")
    _run(argv, dry)


# -- noms propres ------------------------------------------------------------
def resolve_mapped(spoken: str, mapping: dict[str, str]) -> str:
    """Rapproche ce que la reconnaissance a compris d'un nom connu (config) ; sinon texte brut.

    Utile pour les pseudos que la reconnaissance vocale ne sait pas écrire.
    """
    norm = lambda s: re.sub(r"\W+", "", strip_accents(s.lower()))
    q = norm(spoken)
    best, best_s = None, 0.0
    for heard, typed in mapping.items():
        s = SequenceMatcher(None, q, norm(heard)).ratio()
        if s > best_s:
            best, best_s = typed, s
    return best if best is not None and best_s >= 0.7 else spoken


def type_prefix(text: str, cfg: dict, dry: bool = False) -> None:
    """Comme type_text, mais si un caractère n'est pas tapable avec le layout, tape ce qui le précède.

    (CyberRealm refuse tout le texte avant d'envoyer la moindre touche, donc pas de saisie partielle.)
    """
    for _ in range(8):
        try:
            return type_text(text, cfg, dry)
        except WindowError as e:
            m = re.search(r"non tapable.*'(.)'", e.detail)
            if not m or m.group(1) not in text:
                raise
            text = text[: text.index(m.group(1))].rstrip()
            if len(text) < 5:
                raise


def wait_title(targets: list[str], prefix: str, dry: bool = False, timeout: float = 3.0) -> None:
    """Vérifie que la fenêtre ciblée affiche bien `prefix` dans son titre (sinon WindowError no_match).

    Garde-fou avant une action destructrice (fermer un onglet). Nécessite CyberRealm (seule source
    fiable des titres ici) : ailleurs, on refuse plutôt que d'agir à l'aveugle.
    """
    if dry:
        print(f"  [dry-run] vérification du titre : « {prefix[:40]} »")
        return
    if not cyberrealm_available():
        raise WindowError("no_match", "vérification du titre impossible sans CyberRealm")
    norm = lambda x: re.sub(r"\s+", " ", strip_accents(x.lower())).strip()
    want = norm(prefix)[:40]
    end = time.monotonic() + timeout
    while True:
        w = cyberrealm_find(targets)
        if w and norm(str(w.get("title", ""))).startswith(want):
            return
        if time.monotonic() >= end:
            raise WindowError("no_match", f"le titre de la fenêtre ne correspond pas à « {prefix[:40]} »")
        time.sleep(0.2)
