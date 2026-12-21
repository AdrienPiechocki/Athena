"""Contexte courant, relevé à CHAQUE demande : fenêtres ouvertes, fenêtre active, onglets des navigateurs.

Il sert à (1) résoudre ce que l'utilisateur désigne (« va sur twitch » : fenêtre ou onglet ?),
(2) viser la fenêtre active (« ferme cette fenêtre »), (3) adapter l'action à l'application active
(raccourcis différents selon l'appli), (4) éviter de relancer une appli déjà ouverte.
Sans CyberRealm, la liste de fenêtres est vide et les commandes retombent sur leur comportement de base.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from . import browser, desktop, tray, windows, web
from .text import STOP, tokenize


EDITORS = {"kate", "kwrite", "gedit", "texteditor", "gnome-text-editor", "writer", "libreoffice-writer", "code", "codium",
           "vscodium", "zed", "obsidian", "ghostwriter", "marktext",
           "discord", "vesktop", "legcord"}
PLAYERS = {"mpv", "vlc", "haruna", "dragonplayer", "totem", "celluloid", "showtime", "clapper"}


def app_key(w: dict | None) -> str:
    """'org.kde.konsole' -> 'konsole' (minuscules)."""
    return str((w or {}).get("app_id", "")).split(".")[-1].lower()


def pretty(w: dict) -> str:
    k = str(w.get("app_id", "")).split(".")[-1]
    return k[:1].upper() + k[1:]


@dataclass
class Context:
    windows: list[dict] = field(default_factory=list)
    active: dict | None = None
    tabs: list[dict] = field(default_factory=list)
    extra_browsers: list = field(default_factory=list)  # app_id déclarés dans la config (`browsers`)
    page: list[dict] = field(default_factory=list)       # ce que l'onglet affiché propose (extension Firefox)
    just_opened: str = ""                             # navigateur lancé par la commande précédente de la phrase
    page_next: bool = False                            # la commande suivante de la phrase agit dans une page
    backend: str = ""                                 # bureau détecté (cyberrealm, sway, kde…)
    tray: list[dict] = field(default_factory=list)     # icônes de la barre système
    activity: tuple = ()                              # ce que vous faites : writing, watching
    kinds: tuple = ()                                 # nature attendue de la fenêtre (phrase enchaînée)
    commands: dict = field(default_factory=dict)  # id -> Command (pour les commandes qui en délèguent d'autres)

    @property
    def active_app(self) -> str:
        return app_key(self.active)

    @property
    def background(self) -> list[dict]:
        """Applications de la barre système qui n'ont aucune fenêtre ouverte."""
        shown = {p for w in self.windows for p in str(w.get("app_id", "")).lower().split(".")}
        return [i for i in self.tray if not shown & set(i["names"])]

    @property
    def visible(self) -> list[dict]:
        return [w for w in self.windows if not w.get("hidden")]

    def has_app(self, name: str) -> bool:
        return any(app_key(w) == name for w in self.windows)

    def browser_windows(self, key: str = "") -> list[tuple[str, dict]]:
        """[(clé, fenêtre)] des navigateurs ouverts (tous, ou seulement `key`)."""
        found = [(browser.identify(w.get("app_id", ""), self.extra_browsers), w) for w in self.windows]
        return [(k, w) for k, w in found if k and (not key or k == key)]

    def target_browser(self, key: str = "") -> tuple[str, dict] | None:
        """Le navigateur visé : la fenêtre active, sinon le navigateur par défaut, sinon le premier ouvert."""
        found = self.browser_windows(key)
        if not found:
            return None
        for k, w in found:
            if self.active and w.get("wid") == self.active.get("wid"):
                return k, w
        default = browser.default_key() if len({k for k, _ in found}) > 1 else None
        return next((x for x in found if x[0] == default), found[0])

    def summary(self) -> str:
        if not self.windows:
            return f"contexte [{self.backend or 'aucun bureau reconnu'}] : (aucune fenêtre connue)"
        names = ", ".join(pretty(w) for w in self.visible)
        doing = "+".join({"writing": "rédaction", "watching": "visionnage"}[a] for a in self.activity)
        return (f"contexte [{self.backend}] : active={self.active_app or '-'} ; ouvertes=[{names}] ; "
                + (f"activité={doing} ; " if doing else "") +
                f"onglets={len(self.tabs)}" + (f" ; page={len(self.page)} éléments" if self.page else "")
                + (f" ; arrière-plan=[{', '.join(i['name'] for i in self.background)}]" if self.background else ""))


def gather(cfg: dict, commands: dict | None = None) -> Context:
    ctx = Context(commands=commands or {}, extra_browsers=list(cfg.get("browsers") or []), tray=tray.items())
    b = desktop.get(cfg)
    if not b:
        return ctx
    ctx.backend = b.name
    ctx.windows = b.windows()
    wid = b.active_id()
    ctx.active = next((w for w in ctx.windows if str(w.get("wid")) == str(wid)), None) if wid is not None else None
    keys = list(dict.fromkeys(k for k, _ in ctx.browser_windows()))
    if keys:
        ctx.tabs = browser.open_tabs(keys)
    if ctx.browser_windows():
        ctx.page = web.items()
    ctx.activity = activity(ctx)
    return ctx


def activity(env: Context) -> tuple[str, ...]:
    """Rédaction, visionnage : ce que l'application ou la page devant vous permet de le savoir."""
    app = env.active_app
    if not env.active:
        return ()
    if browser.named(app) is not None:
        return web.activity()
    if app in EDITORS:
        return ("writing",)
    return ("watching",) if app in PLAYERS else ()


def wait_browser(cfg: dict, key: str = "", timeout: float = 10.0) -> Context:
    """Attend la fenêtre d'un navigateur qui vient d'être lancé (au plus `timeout` s), puis renvoie le contexte."""
    end = time.monotonic() + timeout
    while True:
        env = gather(cfg)
        if env.browser_windows(key):
            time.sleep(1.0)   # la fenêtre existe avant d'accepter les raccourcis
            return env
        if not env.backend or time.monotonic() >= end:
            return env
        time.sleep(0.3)


def resolve_target(spoken: str, env: Context, cfg: dict) -> tuple[str, dict] | None:
    """Ce que désigne « twitch » / « discord » : ('window', fenêtre) ou ('tab', onglet), ou None.

    1) nom d'application (alias, app_id) -> fenêtre ; 2) sinon, le meilleur entre les mots du titre
    d'une fenêtre et ceux d'un onglet (à égalité, l'onglet : il amène aussi le navigateur au premier plan).
    """
    spoken, wanted = browser.split_suffix(spoken)
    if wanted is not None:  # « va sur mon dashboard dans firefox » : un onglet, pas une autre fenêtre
        tab, ts = browser.best_tab(spoken, [t for t in env.tabs if not wanted or t.get("browser", wanted) == wanted])
        return ("tab", tab) if tab and ts >= 0.6 else None
    win = windows.match_window(env.windows, windows.expand_targets(spoken, cfg))
    if win:
        return "window", win
    q = [t for t in tokenize(spoken)[1] if t not in STOP]
    best_w, ws = None, 0.0
    for w in env.visible:
        words = set(tokenize(str(w.get("title", "")))[1])
        score = sum(t in words for t in q) / len(q) if q else 0.0
        if score > ws:
            best_w, ws = w, score
    tab, ts = browser.best_tab(spoken, env.tabs)
    if tab and ts >= 0.6 and ts >= ws:
        return "tab", tab
    if best_w and ws >= 0.6:
        return "window", best_w
    return None
