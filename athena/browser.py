"""Navigateurs : reconnaissance, raccourcis et lecture des onglets ouverts.

Aucun navigateur n'offre d'API externe pour lister ses onglets, mais deux familles les écrivent sur disque :

- Gecko (Firefox, LibreWolf, Zen…) : `sessionstore-backups/recovery.jsonlz4` (LZ4 « mozLz40 »), ~15 s de retard ;
- Chromium (Chrome, Brave, Vivaldi, Edge, Opera…) : `Sessions/Session_*` (journal binaire « SNSS »).

Pour les autres, pas de liste : l'exécuteur parcourt les onglets au clavier en lisant le titre de la fenêtre.
"""
from __future__ import annotations

import glob
import json
import os
import re
import shutil
import struct
import subprocess
from dataclasses import dataclass
from difflib import SequenceMatcher
from urllib.parse import urlparse

from .text import STOP, strip_accents, tokenize

MAGIC = b"mozLz40\0"
_GECKO = "*/sessionstore-backups/recovery.jsonlz4"


@dataclass(frozen=True)
class Browser:
    key: str
    name: str
    engine: str                 # gecko | chromium | other
    ids: tuple[str, ...]        # app_id de fenêtre (ou un de ses segments « a.b.c »)
    spoken: tuple[str, ...]     # façons de le nommer
    bins: tuple[str, ...]
    roots: tuple[str, ...] = () # dossiers de profils


def _b(key, name, engine, ids, spoken, bins, roots=()):
    return Browser(key, name, engine, ids, spoken, bins, roots)


BROWSERS: dict[str, Browser] = {b.key: b for b in (
    _b("firefox", "Firefox", "gecko", ("firefox", "firefox-esr", "firefox_firefox"), ("firefox", "fire fox"),
       ("firefox", "firefox-esr"),
       ("~/.config/mozilla/firefox", "~/.mozilla/firefox", "~/snap/firefox/common/.mozilla/firefox",
        "~/.var/app/org.mozilla.firefox/.mozilla/firefox", "~/.var/app/org.mozilla.firefox/config/mozilla/firefox")),
    _b("librewolf", "LibreWolf", "gecko", ("librewolf", "librewolf-community"), ("librewolf", "libre wolf"), ("librewolf",),
       ("~/.librewolf", "~/.config/librewolf/librewolf", "~/.var/app/io.gitlab.librewolf-community/.librewolf")),
    _b("zen", "Zen", "gecko", ("zen", "zen-browser", "zen-alpha", "zen_browser"), ("zen", "zen browser"),
       ("zen-browser", "zen"), ("~/.zen", "~/.config/zen", "~/.var/app/app.zen_browser.zen/.zen")),
    _b("floorp", "Floorp", "gecko", ("floorp",), ("floorp",), ("floorp",), ("~/.floorp", "~/.var/app/one.ablaze.floorp/.floorp")),
    _b("waterfox", "Waterfox", "gecko", ("waterfox",), ("waterfox",), ("waterfox",), ("~/.waterfox",)),
    _b("chrome", "Chrome", "chromium", ("chrome", "google-chrome"), ("chrome", "google chrome", "crome"),
       ("google-chrome-stable", "google-chrome"),
       ("~/.config/google-chrome", "~/.var/app/com.google.Chrome/config/google-chrome")),
    _b("chromium", "Chromium", "chromium", ("chromium", "chromium-browser"), ("chromium",), ("chromium", "chromium-browser"),
       ("~/.config/chromium", "~/snap/chromium/common/chromium", "~/.var/app/org.chromium.Chromium/config/chromium")),
    _b("brave", "Brave", "chromium", ("brave", "brave-browser"), ("brave", "brave browser"), ("brave", "brave-browser"),
       ("~/.config/BraveSoftware/Brave-Browser", "~/.var/app/com.brave.Browser/config/BraveSoftware/Brave-Browser")),
    _b("vivaldi", "Vivaldi", "chromium", ("vivaldi", "vivaldi-stable"), ("vivaldi",), ("vivaldi-stable", "vivaldi"),
       ("~/.config/vivaldi", "~/.var/app/com.vivaldi.Vivaldi/config/vivaldi")),
    _b("edge", "Edge", "chromium", ("edge", "microsoft-edge", "msedge"), ("edge", "microsoft edge"),
       ("microsoft-edge-stable", "microsoft-edge"),
       ("~/.config/microsoft-edge", "~/.var/app/com.microsoft.Edge/config/microsoft-edge")),
    _b("opera", "Opera", "chromium", ("opera",), ("opera",), ("opera",),
       ("~/.config/opera", "~/.var/app/com.opera.Opera/config/opera")),
    _b("epiphany", "Web", "other", ("epiphany",), ("epiphany", "epiphanie"), ("epiphany",)),
    _b("falkon", "Falkon", "other", ("falkon",), ("falkon",), ("falkon",)),
    _b("qutebrowser", "qutebrowser", "other", ("qutebrowser",), ("qutebrowser",), ("qutebrowser",)),
)}
GENERIC_NAMES = ("navigateur", "le navigateur", "navigateur web", "browser", "the browser", "web browser")
ALL_IDS = list(dict.fromkeys(i for b in BROWSERS.values() for i in b.ids))


def identify(app_id: str, extra: list[str] | None = None) -> str | None:
    """app_id d'une fenêtre -> clé du navigateur (None si ce n'en est pas un)."""
    a = str(app_id or "").lower()
    parts = {a, *a.split(".")}
    for key, b in BROWSERS.items():
        if parts & set(b.ids):
            return key
    return a if a and a in [str(x).lower() for x in extra or []] else None


def get(key: str) -> Browser:
    """Navigateur connu, sinon un navigateur « autre » déclaré dans la config (`browsers`)."""
    return BROWSERS.get(key) or Browser(key, key, "other", (key,), (key,), (key,))


def named(spoken: str) -> str | None:
    """Nom dit -> clé de navigateur, "" pour « le navigateur » (n'importe lequel), None si aucun."""
    norm = lambda x: re.sub(r"\W+", "", strip_accents(x.lower()))
    q = norm(spoken)
    if q in map(norm, GENERIC_NAMES):
        return ""
    best, best_s = None, 0.0
    for key, b in BROWSERS.items():
        for n in b.spoken:
            s = SequenceMatcher(None, q, norm(n)).ratio()
            if s > best_s:
                best, best_s = key, s
    return best if best_s >= 0.85 else None


# « … dans firefox / sur brave » : précise le navigateur où chercher l'onglet
_NAMES = "|".join(sorted((re.escape(n) for b in BROWSERS.values() for n in b.spoken), key=len, reverse=True))
_SUFFIX = re.compile(r"\s+(?:(?:dans|sur|in|on)(?:\s+the)?\s+(" + _NAMES + r"|le navigateur|the browser|browser)"
                     r"|de\s+(firefox|le navigateur))\s*$", re.I)


def split_suffix(spoken: str) -> tuple[str, str | None]:
    """« twitch dans brave » -> ("twitch", "brave") ; « … dans le navigateur » -> "" ; sans précision -> None."""
    m = _SUFFIX.search(spoken)
    if not m:
        return spoken, None
    rest = spoken[:m.start()].strip()
    return (rest, named(m.group(1) or m.group(2))) if rest else (spoken, None)


def default_key() -> str | None:
    """Navigateur par défaut du système (xdg-settings)."""
    if not shutil.which("xdg-settings"):
        return None
    try:
        r = subprocess.run(["xdg-settings", "get", "default-web-browser"], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return identify(r.stdout.strip().removesuffix(".desktop")) if r.returncode == 0 else None


# -- onglet vide ---------------------------------------------------------------
_BARE = {"mozilla firefox", "librewolf", "zen browser", "floorp", "waterfox"}   # titre d'une page vierge Gecko
_APP_NAME = re.compile(r"\s+[-—–]\s+(mozilla firefox|google chrome|chromium|brave|vivaldi|opera|microsoft\W*edge"
                       r"|librewolf|zen browser|floorp|waterfox|web)$")
_BLANK = re.compile(r"(nouvel onglet|new tab|speed dial|page de demarrage|start page)( - .*)?")


def is_blank_title(title: str) -> bool:
    """La fenêtre affiche-t-elle un onglet vide ? (le fichier de session, en retard, ne peut pas le dire)"""
    t = strip_accents(str(title).lower().replace("\u200b", "")).strip()
    return t in _BARE or bool(_BLANK.fullmatch(_APP_NAME.sub("", t)))


def page_title(title: str) -> str:
    """« (2) Vidéo - YouTube — Mozilla Firefox » -> « Vidéo - YouTube »."""
    from .windows import without_counter
    clean = without_counter(str(title).replace("\u200b", "")).strip()
    return re.sub(_APP_NAME.pattern, "", clean, flags=re.I)


# -- raccourcis ----------------------------------------------------------------
def tab_modifier(key: str) -> str:
    """Modificateur de « aller à l'onglet n »."""
    return "ctrl" if get(key).engine == "chromium" else "alt"


def mute_keys(key: str) -> str | None:
    return "ctrl+m" if get(key).engine == "gecko" else None   # Chromium n'a pas de raccourci pour ça


def open_argv(key: str, what: str) -> list[str] | None:
    """Ligne de commande pour un nouvel onglet / fenêtre / fenêtre privée (None : pas de programme connu)."""
    b = get(key)
    exe = next((x for x in b.bins if shutil.which(x)), None)
    if not exe or b.engine == "other":
        return None
    if b.engine == "gecko":
        args = {"tab": ["--new-tab", "about:newtab"], "window": ["--new-window", "about:blank"],
                "private": ["--private-window"]}
    else:
        args = {"tab": ["chrome://newtab"], "window": ["--new-window"],
                "private": [{"edge": "--inprivate", "opera": "--private"}.get(key, "--incognito")]}
    return [exe, *args[what]]


# -- sessions Gecko --------------------------------------------------------------
def lz4_block_decompress(src: bytes, size: int) -> bytes:
    out = bytearray()
    i, n = 0, len(src)
    while i < n:
        token = src[i]
        i += 1
        lit = token >> 4
        if lit == 15:
            while True:
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        out += src[i:i + lit]
        i += lit
        if i >= n:
            break
        off = src[i] | (src[i + 1] << 8)
        i += 2
        ml = token & 15
        if ml == 15:
            while True:
                b = src[i]
                i += 1
                ml += b
                if b != 255:
                    break
        ml += 4
        start = len(out) - off
        if off >= ml:
            out += out[start:start + ml]
        else:  # copie chevauchante
            for k in range(ml):
                out.append(out[start + k])
    return bytes(out[:size] if size else out)


def read_jsonlz4(path: str) -> dict:
    raw = open(path, "rb").read()
    if raw[:8] != MAGIC:
        raise ValueError("pas un fichier mozLz40")
    size = int.from_bytes(raw[8:12], "little")
    try:  # lz4 est bien plus rapide s'il est installé
        import lz4.block
        data = lz4.block.decompress(raw[12:], uncompressed_size=size)
    except ImportError:
        data = lz4_block_decompress(raw[12:], size)
    return json.loads(data)


def extract_tabs(session: dict) -> list[dict]:
    """[{title, url, pos (1-based dans sa fenêtre), window, selected}] pour toutes les fenêtres."""
    tabs = []
    for w, win in enumerate(session.get("windows", [])):
        for p, tab in enumerate(win.get("tabs", []), 1):
            entries = tab.get("entries") or []
            if not entries:
                continue
            e = entries[min(max(tab.get("index", len(entries)), 1), len(entries)) - 1]
            tabs.append({"title": e.get("title") or e.get("url", ""), "url": e.get("url", ""),
                         "pos": p, "window": w, "selected": p == win.get("selected")})
    return tabs



# -- sessions Chromium (SNSS) ------------------------------------------------------
def _pickle_navigation(data: bytes) -> tuple[int, int, str, str]:
    """UpdateTabNavigation : [taille][tab_id][index][url utf-8][titre utf-16], chaînes alignées sur 4 octets."""
    tab_id, index, n = struct.unpack_from("<iii", data, 4)
    off = 16
    url = data[off:off + n].decode("utf-8", "replace")
    off += (n + 3) & ~3
    (m,) = struct.unpack_from("<i", data, off)
    title = data[off + 4:off + 4 + 2 * m].decode("utf-16-le", "replace")
    return tab_id, index, url, title


def read_snss(path: str) -> list[dict]:
    """Rejoue le journal d'une session Chromium -> mêmes dictionnaires que `extract_tabs`."""
    with open(path, "rb") as f:
        raw = f.read()
    if raw[:4] != b"SNSS" or int.from_bytes(raw[4:8], "little") not in (1, 3):
        raise ValueError("session Chromium illisible (chiffrée ou format inconnu)")
    tabs: dict[int, dict] = {}
    selected: dict[int, int] = {}     # fenêtre -> position de l'onglet affiché
    closed_windows: set[int] = set()

    def tab(i: int) -> dict:
        return tabs.setdefault(i, {"window": 0, "pos": 0, "current": None, "navs": {}})

    off = 8
    while off + 3 <= len(raw):
        size = int.from_bytes(raw[off:off + 2], "little")
        cmd, data = raw[off + 2], raw[off + 3:off + 2 + size]
        if not size or off + 2 + size > len(raw):
            break                     # dernière commande en cours d'écriture
        off += 2 + size
        try:
            if cmd == 6:
                tid, index, url, title = _pickle_navigation(data)
                tab(tid)["navs"][index] = (url, title)
                continue
            a, b = struct.unpack_from("<ii", data)
        except struct.error:
            continue
        if cmd == 0:
            tab(b)["window"] = a
        elif cmd == 2:
            tab(a)["pos"] = b
        elif cmd == 7:
            tab(a)["current"] = b
        elif cmd == 8:
            selected[a] = b
        elif cmd == 16:
            tabs.pop(a, None)
        elif cmd == 17:
            closed_windows.add(a)

    out, rank = [], {}
    for t in sorted(tabs.values(), key=lambda t: (t["window"], t["pos"])):
        if not t["navs"] or t["window"] in closed_windows:
            continue
        url, title = t["navs"].get(t["current"]) or t["navs"][max(t["navs"])]
        rank[t["window"]] = pos = rank.get(t["window"], 0) + 1
        out.append({"title": title or url, "url": url, "pos": pos, "window": t["window"],
                    "selected": selected.get(t["window"]) == pos - 1})
    return out


# -- onglets ouverts ---------------------------------------------------------------
def _newest(roots: tuple[str, ...], patterns: tuple[str, ...]) -> str | None:
    files = [f for r in roots for p in patterns for f in glob.glob(os.path.join(os.path.expanduser(r), p))]
    return max(files, key=os.path.getmtime) if files else None


def session_file(key: str = "firefox") -> str | None:
    b = get(key)
    if b.engine == "gecko":
        return _newest(b.roots, (_GECKO,))
    if b.engine != "chromium":
        return None
    plain = _newest(b.roots, ("*/Sessions/Session_*", "Sessions/Session_*"))
    secret = _newest(b.roots, ("*/Sessions_Encrypted/Session_*", "Sessions_Encrypted/Session_*"))
    if plain and secret and os.path.getmtime(secret) - os.path.getmtime(plain) > 3600:
        return None   # le navigateur n'écrit plus que la version chiffrée : la claire est périmée
    return plain


def browser_tabs(key: str) -> list[dict] | None:
    """Onglets d'un navigateur, ou None si sa liste n'est pas lisible."""
    f = session_file(key)
    if not f:
        return None
    try:
        tabs = extract_tabs(read_jsonlz4(f)) if get(key).engine == "gecko" else read_snss(f)
    except (OSError, ValueError) as e:
        print(f"  ! session {get(key).name} illisible : {e}")
        return None
    return [{**t, "browser": key, "window": f"{key}:{t['window']}"} for t in tabs]


def open_tabs(keys: list[str] | None = None) -> list[dict]:
    """Onglets des navigateurs `keys` (ouverts). Sans précision : celui dont la session est la plus récente."""
    if keys is None:
        found = [(os.path.getmtime(f), k) for k in BROWSERS if (f := session_file(k))]
        keys = [max(found)[1]] if found else []
    return [t for k in keys for t in browser_tabs(k) or []]


def _words(tab: dict) -> set[str]:
    host = urlparse(tab["url"]).netloc.replace("-", ".").split(".")
    return {t for t in tokenize(tab["title"])[1] + [h.lower() for h in host if h]}


def best_tab(spoken: str, tabs: list[dict]) -> tuple[dict | None, float]:
    """(meilleur onglet, score 0-1) : part des mots dits retrouvés dans le titre ou le nom de domaine."""
    q = [t for t in tokenize(spoken)[1] if t not in STOP]
    if not q:
        return None, 0.0
    best, best_key = None, (0.0, 0)
    for tab in tabs:
        words = _words(tab)
        hits = sum(1 for w in q if any(w == x or (len(w) >= 4 and not (w in x and len(x) - len(w) >= 2) and SequenceMatcher(None, w, x).ratio() >= 0.8)
                                       for x in words))
        key = (hits / len(q), -len(words))  # à score égal : le titre le plus court (le plus précis)
        if key > best_key:
            best, best_key = tab, key
    return best, best_key[0]


def resolve_tab(spoken: str, tabs: list[dict] | None = None, min_score: float = 0.6) -> dict | None:
    """Onglet le mieux rapproché de ce qui a été dit (titre + nom de domaine), tolérant aux erreurs d'oreille."""
    tab, score = best_tab(spoken, open_tabs() if tabs is None else tabs)
    return tab if tab and score >= min_score else None
