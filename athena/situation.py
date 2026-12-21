"""La situation devant vous (fenêtre active, site affiché) : elle passe AVANT le catalogue général.

Une commande peut déclarer `when: {nature: {fr: [...], en: [...]}}` : des phrases courtes qui n'ont de sens que
devant ce type de fenêtre (« descends », « cherche … » devant YouTube). Natures, de la plus précise à la plus
générale : writing, watching (activité en cours), youtube, wikipedia, maps, nextcloud, mail, video, chat, terminal, files, browser, window.
"""
from __future__ import annotations

import re

from . import browser
from .text import tokenize

APPS = {
    "terminal": {"konsole", "kitty", "alacritty", "foot", "wezterm", "ghostty", "terminal", "xterm", "ptyxis", "kgx"},
    "files": {"dolphin", "nautilus", "thunar", "nemo", "pcmanfm"},
    "chat": {"discord", "vesktop", "legcord"},
}
SITES = {   # dernier morceau du titre de la page
    "youtube": ("youtube", "video"), "wikipedia": ("wikipedia",), "wikipédia": ("wikipedia",),
    "google maps": ("maps",), "openstreetmap": ("maps",), "twitch": ("video",), "netflix": ("video",),
    "nextcloud": ("nextcloud",), "proton mail": ("mail",), "gmail": ("mail",), "outlook": ("mail",), "roundcube": ("mail",),
}
NAMES = {   # « va sur X » : ce qu'on aura devant soi ensuite (le titre de la fenêtre suit avec retard)
    "youtube": ("youtube", "video", "browser"), "wikipedia": ("wikipedia", "browser"), "twitch": ("video", "browser"),
    "netflix": ("video", "browser"), "nextcloud": ("nextcloud", "browser"), "mail": ("mail", "browser"), "mails": ("mail", "browser"),
    "proton": ("mail", "browser"), "gmail": ("mail", "browser"), "discord": ("chat",), "terminal": ("terminal",),
    "console": ("terminal",), "konsole": ("terminal",), "dolphin": ("files",), "fichiers": ("files",),
    "files": ("files",), "firefox": ("browser",), "navigateur": ("browser",), "browser": ("browser",),
}
NAMED_BY = {"window.focus": "target", "app.open": "app", "browser.tab.goto": "tab", "web.site": "what"}
FIXED = {"app.terminal": "terminal", "files.home": "files", "web.browser": "navigateur"}


def kinds(env) -> tuple[str, ...]:
    """Les natures de la fenêtre active, de la plus précise à la plus générale."""
    if not env or not env.active:
        return ()
    found: list[str] = list(env.activity)   # ce que vous êtes en train de faire passe avant le site
    app = env.active_app
    if browser.named(app) is not None:
        page = browser.page_title(str(env.active.get("title", "")))
        site = re.split(r"\s[-—–|·]\s", page)[-1].strip().lower()
        found += [*SITES.get(site, ()), "browser"]
    found += [kind for kind, apps in APPS.items() if app in apps]
    return (*found, "window")


def after(match) -> tuple[str, ...] | None:
    """Les natures attendues une fois cette commande exécutée ; None si elle ne change pas de fenêtre."""
    cid = match.command.id
    if cid.startswith("web.search"):
        name = match.command.engine if match.command.engine != "default" else "navigateur"
    elif cid in NAMED_BY:
        name = str(match.slots.get(NAMED_BY[cid], ""))
    elif cid in FIXED:
        name = FIXED[cid]
    else:
        return None
    for word in tokenize(name)[1]:
        if word in NAMES:
            return (*NAMES[word], "window")
    return ("window",)   # ailleurs, sans qu'on sache où : surtout pas l'ancien contexte
