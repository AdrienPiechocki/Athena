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

from . import layout
from .text import strip_accents


class WindowError(Exception):
    """code : no_focus (aucun outil/fenêtre introuvable) | no_input (aucun outil de saisie)."""

    def __init__(self, code: str, detail: str = "", app: str = ""):
        super().__init__(detail or code)
        self.code, self.detail, self.app = code, detail, app


def _run(argv: list[str], dry: bool) -> int:
    if dry:
        print("  [dry-run]", argv)
        return 0
    return subprocess.run(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10).returncode


# -- CyberRealm (IPC via cyberrealm-exec) -----------------------------------
def cyberrealm_available() -> bool:
    sock = os.path.join(os.environ.get("XDG_RUNTIME_DIR", ""), "cyberrealm-0")
    return bool(shutil.which("cyberrealm-exec")) and os.path.exists(sock)


def click(wid, x: float, y: float, button: str = "right", dry: bool = False) -> bool:
    """Vrai clic de souris dans une fenêtre CyberRealm (coordonnées depuis son coin haut gauche).
    False : autre bureau, ou CyberRealm qui ne connaît pas encore `click`."""
    argv = ["cyberrealm-exec", "click", str(wid), str(round(x)), str(round(y)), button]
    if dry:
        print("  [dry-run]", argv)
        return True
    if not cyberrealm_available():
        return False
    try:
        return subprocess.run(argv, capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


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


def match_windows(wins: list[dict], targets: list[str], fuzzy: bool = True) -> list[dict]:
    """TOUTES les fenêtres de la première cible qui correspond (une appli peut avoir plusieurs fenêtres)."""
    for t in targets:
        t = t.lower()
        hit = [w for w in wins if str(w.get("app_id", "")).lower() == t
               or str(w.get("app_id", "")).lower().split(".")[-1] == t.split(".")[-1]]
        if hit:
            return hit
    if fuzzy:  # 2e passage : approximatif (erreurs de transcription)
        for t in targets:
            t = t.lower().split(".")[-1]
            hit = [w for w in wins if len(t) >= 4 and SequenceMatcher(
                None, t, str(w.get("app_id", "")).lower().split(".")[-1]).ratio() >= 0.85]
            if hit:
                return hit
    return []


def match_window(wins: list[dict], targets: list[str], fuzzy: bool = True) -> dict | None:
    """Première fenêtre dont l'app_id correspond à l'une des cibles (ordre des cibles)."""
    hit = match_windows(wins, targets, fuzzy)
    return hit[0] if hit else None


def cyberrealm_find(targets: list[str]) -> dict | None:
    return match_window(cyberrealm_windows(), targets)


def _backend(cfg: dict | None = None):
    from . import desktop  # import tardif : desktop dépend de ce module
    return desktop.get(cfg)


def _need_backend(cfg: dict | None):
    b = _backend(cfg)
    if not b:
        raise WindowError("no_focus", "aucun bureau reconnu (voir `athena doctor`, ou réglez `desktop` / `window_focus_cmd`)")
    return b


def window_action_wid(action: str, wid, dry: bool = False, cfg: dict | None = None) -> None:
    """focus | close | pin | hide sur une fenêtre connue par son id (selon les capacités du bureau)."""
    _need_backend(cfg).act(action, wid, dry)


def window_action(action: str, targets: list[str], cfg: dict, dry: bool = False) -> None:
    """focus | close | pin | hide sur la première fenêtre qui correspond aux cibles."""
    b = _need_backend(cfg)
    w = b.find(targets)
    if not w:
        raise WindowError("no_focus", f"fenêtre introuvable : {', '.join(targets)}")
    if action == "close":  # fermer est irréversible : jamais au hasard parmi plusieurs fenêtres de la même appli
        n = len(match_windows(b.windows(), targets)) if not hasattr(b, "find_all") else len(b.find_all(targets))
        if n > 1:
            raise WindowError("ambiguous", f"{n} fenêtres correspondent à {targets[0]} : celle-ci n'a pas été fermée",
                              app=targets[0])
    b.act(action, w["wid"], dry)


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
    if not custom and _backend(cfg):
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
EVDEV[";"] = 39
EVDEV.update({f"f{i}": 58 + i for i in range(1, 11)})


def parse_combo(combo: str) -> tuple[list[str], str]:
    """'ctrl+shift+Tab' -> (['ctrl','shift'], 'tab')."""
    parts = [p.strip().lower() for p in combo.split("+") if p.strip()]
    mods = [MODS[p] for p in parts[:-1]]
    if any(p not in MODS for p in parts[:-1]) and not mods:
        raise ValueError(combo)
    return mods, parts[-1]


def _input_tools() -> list[str]:
    """Outils de saisie disponibles, par ordre de préférence. xdotool : session X11 seulement."""
    tools = [t for t in ("wtype", "ydotool") if shutil.which(t)]
    if shutil.which("xdotool") and os.environ.get("XDG_SESSION_TYPE", "").lower() != "wayland":
        tools.append("xdotool")
    return tools


_NO_INPUT = ("aucun outil de saisie fonctionnel : wtype (wlroots), ydotool (partout, demande le démon ydotoold) "
             "ou xdotool (X11)")


def _key_argv(tool: str, mods: list[str], key: str, cfg: dict | None = None) -> list[str] | None:
    sym = KEYSYM.get(key, key.upper() if re.fullmatch(r"f\d+", key) else key)
    if tool == "wtype":
        argv = ["wtype"]
        for m in mods:
            argv += ["-M", "logo" if m == "super" else m]
        argv += ["-k", sym]
        for m in reversed(mods):
            argv += ["-m", "logo" if m == "super" else m]
        return argv
    if tool == "ydotool":
        phys = layout.physical_key(key, cfg)  # AZERTY : Ctrl+W = touche physique « Z »
        if phys not in EVDEV:
            return None
        codes = [EVDEV_MOD[m] for m in mods] + [EVDEV[phys]]
        return ["ydotool", "key", *[f"{c}:1" for c in codes], *[f"{c}:0" for c in reversed(codes)]]
    return ["xdotool", "key", "+".join(mods + [sym])]


def keys(combo: str, cfg: dict, dry: bool = False) -> None:
    mods, key = parse_combo(combo)
    if cyberrealm_available() and _cyberrealm_input("key", combo, dry):
        return
    for tool in _input_tools():  # le premier qui réussit (wtype échoue sur KDE/GNOME : on passe à ydotool)
        argv = _key_argv(tool, mods, key, cfg)
        if argv and _run(argv, dry) == 0:
            return
    raise WindowError("no_input", _NO_INPUT)


def _paste(text: str, cfg: dict, dry: bool) -> bool:
    """wl-copy + Ctrl+V, puis remet l'ancien presse-papiers (s'il contenait du texte)."""
    old = None
    if not dry and shutil.which("wl-paste"):
        types = subprocess.run(["wl-paste", "--list-types"], capture_output=True, text=True, timeout=3)
        if types.returncode == 0 and "text/plain" in types.stdout:
            r = subprocess.run(["wl-paste", "--no-newline"], capture_output=True, timeout=3)
            old = r.stdout if r.returncode == 0 else None
    if _run(["wl-copy", "--", text], dry) != 0:
        return False
    keys("ctrl+v", cfg, dry)
    if old is not None:
        time.sleep(0.4)  # laisser l'appli lire le presse-papiers avant de le restaurer
        subprocess.run(["wl-copy"], input=old, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
    return True


# la ponctuation « typographique » d'un texte copié, remplacée par celle du clavier
_PLAIN = str.maketrans({"’": "'", "‘": "'", "“": '"', "”": '"', "«": '"', "»": '"', "…": "...", "–": "-", "—": "-",
                        "\u00a0": " ", "\u202f": " ", "œ": "oe", "Œ": "Oe"})


def type_text(text: str, cfg: dict, dry: bool = False) -> None:
    """Tape du texte.

    wtype / xdotool envoient des caractères (indépendants de la disposition). ydotool envoie des touches
    PHYSIQUES : hors disposition US, le texte sortirait faux (« la tarte » -> « lq tqrte »). On passe alors par
    le presse-papiers (wl-copy + Ctrl+V), ou on refuse : mieux vaut ne rien taper que taper n'importe quoi.
    `type_via_clipboard: true` force le presse-papiers.
    """
    if "\n" in text and shutil.which("wl-copy") and _paste(text, cfg, dry):
        return   # collé : tapé touche par touche, chaque retour à la ligne serait un « Entrée »
    if cyberrealm_available():
        try:
            if _cyberrealm_input("type", text, dry):
                return
        except WindowError as e:   # un caractère absent du clavier : rien n'a été tapé
            plain = text.translate(_PLAIN)
            if plain != text:
                try:
                    if _cyberrealm_input("type", plain, dry):
                        return
                except WindowError:
                    pass
            if shutil.which("wl-copy") and _paste(text, cfg, dry):
                return
            raise e
    lay = layout.current(cfg)
    has_clip = bool(shutil.which("wl-copy"))
    if cfg.get("type_via_clipboard") and has_clip and _paste(text, cfg, dry):
        return
    for tool in _input_tools():
        if tool == "ydotool" and lay != "us":
            if has_clip and _paste(text, cfg, dry):
                return
            raise WindowError("no_input", f"ydotool tape en QWERTY (disposition « {lay or 'inconnue'} ») : "
                                          "installez wl-clipboard ou réglez `keyboard_layout: us` dans config.yaml")
        argv = {"wtype": ["wtype", "--", text], "ydotool": ["ydotool", "type", "--", text],
                "xdotool": ["xdotool", "type", "--delay", "25", "--", text]}[tool]
        if _run(argv, dry) == 0:
            return
    raise WindowError("no_input", _NO_INPUT)


# -- noms propres ------------------------------------------------------------
def resolve_mapped(spoken: str, mapping: dict[str, str], strict: bool = False) -> str | None:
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
    if best is not None and best_s >= 0.7:
        return best
    return None if strict else spoken


_ON_DISCORD = re.compile(r"\s+(?:sur|on) discorde?$", re.I)   # où l'écrire, pas ce qu'il faut écrire


def without_place(spoken: str) -> str:
    """« thibaut sur discord » -> « thibaut »."""
    return _ON_DISCORD.sub("", spoken)


def split_contact(spoken: str, contacts: dict[str, str]) -> tuple[str, str]:
    """« jules bonjour ça va » -> (pseudo, « bonjour ça va »). Le contact doit être CONNU (config.yaml) :
    on n'écrit jamais à quelqu'un dont on a deviné le nom. Retourne ('', spoken) sinon."""
    spoken = _ON_DISCORD.sub("", spoken)
    words = spoken.split()
    norm = lambda s: re.sub(r"\W+", "", strip_accents(s.lower()))
    best, best_n, best_s = "", 0, 0.0
    for heard, typed in contacts.items():
        n = len(heard.split())
        if n > len(words):
            continue
        s = SequenceMatcher(None, norm(" ".join(words[:n])), norm(heard)).ratio()
        if s >= 0.75 and (s, n) > (best_s, best_n):
            best, best_n, best_s = typed, n, s
    message = _elide(" ".join(words[best_n:]).strip())
    if best:
        return best, message
    # « joyeux anniversaire À THIBAUT » : le contact à la fin, après le dernier « à »
    for i in range(len(words) - 2, 0, -1):
        if words[i].lower() in ("à", "a", "to"):
            name = norm(" ".join(words[i + 1:]))
            score, typed = max(((SequenceMatcher(None, name, norm(h)).ratio(), t) for h, t in contacts.items()),
                               default=(0, ""))
            return (typed, _elide(" ".join(words[:i]))) if score >= 0.8 else ("", spoken)
    return "", spoken


def _elide(text: str) -> str:
    """« j arrive », « l ami », « qu il vient » -> « j'arrive »… (la reconnaissance coupe aux apostrophes)."""
    return re.sub(r"\b(qu|[ldjnmcst])\s+(?=[a-zàâäéèêëîïôöùûüç])", r"\1'", text, flags=re.I)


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


def without_counter(title: str) -> str:
    """« (2) Boîte de réception » -> « Boîte de réception » : le nombre de non-lus change sans cesse."""
    return re.sub(r"^\s*\(\d+\+?\)\s*", "", title)


def wait_title(targets: list[str], prefix: str, dry: bool = False, timeout: float = 3.0, cfg: dict | None = None) -> None:
    """Vérifie que la fenêtre ciblée affiche bien `prefix` dans son titre (sinon WindowError no_match).

    Garde-fou avant une action destructrice (fermer un onglet). Nécessite un bureau qui donne les titres
    de fenêtres : sans lui on refuse plutôt que d'agir à l'aveugle.
    """
    if dry:
        print(f"  [dry-run] vérification du titre : « {prefix[:40]} »")
        return
    backend = _backend(cfg)
    if not backend:
        raise WindowError("no_match", "vérification du titre impossible : aucun bureau reconnu (voir `athena doctor`)")
    norm = lambda x: re.sub(r"\s+", " ", strip_accents(without_counter(x).lower())).strip()
    want = norm(prefix)[:40]
    end = time.monotonic() + timeout
    while True:
        w = backend.find(targets)
        if w and norm(str(w.get("title", ""))).startswith(want):
            return
        if time.monotonic() >= end:
            raise WindowError("no_match", f"le titre de la fenêtre ne correspond pas à « {prefix[:40]} »")
        time.sleep(0.2)
