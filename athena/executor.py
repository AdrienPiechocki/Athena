"""Exécution des commandes. Jamais de shell : on passe une liste d'arguments."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from difflib import SequenceMatcher
from urllib.parse import quote_plus, urlparse

from . import appui, attach, audio, bookmarks, browser, context, desktop, fileops, files, memory, player, selection, situation, textpick, tray, vocabulary, web, windows
from .apps import display_name, resolve_app
from .retrieval import Match
from .text import STOP, parse_duration, strip_accents, tokenize

MSG = {
    "fr": {"no_app": "Je ne trouve pas l'application {app}", "missing": "Le programme {prog} est introuvable",
           "failed": "La commande a échoué", "no_term": "Aucun terminal trouvé",
           "no_focus": "Je ne trouve pas la fenêtre", "no_input": "Je ne peux pas envoyer de touches",
           "no_contact": "Je ne connais pas ce contact : ajoutez-le dans athena config", "no_message": "Quel message ?",
           "no_tab": "Je ne trouve pas cet onglet", "no_match": "Je ne trouve pas cet onglet",
           "no_file": "Je ne trouve aucun fichier", "no_rg": "ripgrep n'est pas installé", "no_recent": "Aucune recherche récente",
           "no_nth": "Il n'y a pas de résultat {n}",
           "no_active": "Aucune fenêtre active", "no_target": "Je ne trouve ni fenêtre ni onglet {target}",
           "no_stream": "Je n'entends rien de tel en ce moment",
           "no_quit": "{app} n'a pas d'entrée pour quitter dans son menu", "no_background": "Aucune application en arrière-plan",
           "no_bookmark": "Je ne trouve pas ce marque-page", "no_bookmarks": "Je ne trouve aucun marque-page",
           "no_browser": "Aucun navigateur n'est ouvert", "not_open": "{app} n'est pas ouvert",
           "no_mute": "{app} n'a pas de raccourci pour couper le son d'un onglet", "ambiguous": "Il y a plusieurs fenêtres {app}, je n'y ai pas touché : dites « ferme cette fenêtre »", "no_context": "Je ne vois aucune fenêtre",
           "focused": "Je passe sur {app}", "no_choice": "Je ne connais pas le choix {value}",
           "autoplay": "Firefox bloque la lecture : autorisez l'audio pour ce site",
           "no_video": "Aucune vidéo n'est ouverte sur cette page", "no_selection": "Rien n'est sélectionné", "one_file": "Sélectionnez un seul fichier", "copied_file": "J'ai copié {name}", "files": "{count} fichiers", "no_text": "Je ne trouve pas ce texte", "attached": "J'ai joint {name}, sans envoyer", "no_dropzone": "Ouvrez d'abord un mail ou une conversation", "unreadable": "Je ne peux pas lire le texte de cette fenêtre", "no_search": "Je ne vois pas de recherche à retirer", "no_field": "Je ne trouve pas de champ de recherche sur cette page", "no_ext": "L'extension Athena de Firefox ne répond pas",
           "opened": "J'ouvre {name}", "short_folder": "Il n'y en a pas autant dans ce dossier", "no_shown": "Je ne sais pas quel dossier est affiché"},
    "en": {"no_app": "I can't find the application {app}", "missing": "The program {prog} is missing",
           "failed": "The command failed", "no_term": "No terminal found",
           "no_focus": "I can't find the window", "no_input": "I can't send key presses",
           "no_contact": "I don't know that contact: add it in athena config", "no_message": "What message?",
           "no_tab": "I can't find that tab", "no_match": "I can't find that tab",
           "no_file": "I can't find any file", "no_rg": "ripgrep is not installed", "no_recent": "No recent search",
           "no_nth": "There is no result {n}",
           "no_active": "No active window", "no_target": "I can't find a window or tab {target}",
           "no_stream": "Nothing like that is playing",
           "no_quit": "{app} has no quit entry in its menu", "no_background": "No background application",
           "no_bookmark": "I can't find that bookmark", "no_bookmarks": "I can't find any bookmark",
           "no_browser": "No browser is open", "not_open": "{app} is not open",
           "no_mute": "{app} has no shortcut to mute a tab", "ambiguous": "There are several {app} windows, I left them alone: say \"close this window\"", "no_context": "I can't see any window",
           "focused": "Switching to {app}", "no_choice": "I don't know the choice {value}",
           "autoplay": "Firefox is blocking playback: allow audio for this site",
           "no_video": "No video is open on this page", "no_selection": "Nothing is selected", "one_file": "Select a single file", "copied_file": "I copied {name}", "files": "{count} files", "no_text": "I can't find that text", "attached": "I attached {name}, not sent", "no_dropzone": "Open an email or a conversation first", "unreadable": "I can't read the text of this window", "no_search": "I don't see a search to clear", "no_field": "I can't find a search field on this page", "no_ext": "The Athena extension in Firefox is not answering",
           "opened": "Opening {name}", "short_folder": "There aren't that many in this folder", "no_shown": "I don't know which folder is shown"},
}
MEDIA_CLOSED = {"fr": "Vidéo fermée", "en": "Video closed"}
MONTHS = {
    "fr": "janvier février mars avril mai juin juillet août septembre octobre novembre décembre".split(),
    "en": "January February March April May June July August September October November December".split(),
}
DAYS = {
    "fr": "lundi mardi mercredi jeudi vendredi samedi dimanche".split(),
    "en": "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split(),
}
TERMINALS = ["kitty", "alacritty", "foot", "wezterm", "konsole", "gnome-terminal", "xfce4-terminal", "xterm"]
DESKTOP_TERMINALS = {"KDE": ["konsole"], "GNOME": ["ptyxis", "gnome-terminal", "kgx"], "XFCE": ["xfce4-terminal"]}
_SPLIT_TARGETS = re.compile(r"\s+(?:et|and)\s+|\s*,\s*")  # « firefox et console », « firefox, konsole »
# ce qu'est la chose, pas son nom
_SORTS = {"dossier", "folder", "fichier", "file", "video", "photo", "image", "document", "film", "morceau", "page",
          "stream", "live", "direct", "chaine", "channel"}
_STREAM = re.compile(r"^(?:l[ea] |the )?(?:stream|live|cha[iî]ne|channel) (?:de |d |of )?(.+)", re.I)
_PLAYERS = context.PLAYERS
_LOCAL = re.compile(r"\s*(?:(?:de|sur) (?:l ordinateur|mon ordinateur|la machine)|en local|on (?:my|the) computer)$")
DICTATE_SECONDS = 30   # le temps d'entendre la question puis de dire son message
BEFORE: list = []    # accroches des extensions : f(match, cfg, dry, env, msgs) -> réponse ou None
VIEWERS: list = []   # titres de visionneuses intégrées à une page
_VAR = re.compile(r"\{(\w+)(?:\|(\w+))?\}")


def _context(lang: str) -> dict[str, str]:
    now = datetime.now()
    if lang == "fr":
        time = f"{now.hour} heures {now.minute:02d}" if now.minute else f"{now.hour} heures"
        date = f"{DAYS[lang][now.weekday()]} {now.day} {MONTHS[lang][now.month - 1]} {now.year}"
    else:
        time = now.strftime("%-I:%M %p")
        date = f"{DAYS[lang][now.weekday()]}, {MONTHS[lang][now.month - 1]} {now.day}, {now.year}"
    return {"time": time, "date": date, "home": os.path.expanduser("~")}


def _fill(template: str, ctx: dict) -> str:
    def sub(m: re.Match) -> str:
        v = str(ctx[m.group(1)])
        if m.group(2) == "short":
            v = v[:50].rstrip()
        return quote_plus(v) if m.group(2) == "url" else v
    return _VAR.sub(sub, template)


def _fill_url(template: str, ctx: dict) -> str:
    """Les variables au milieu d'une adresse sont encodées ; « {home}/… » et « {adresse} » seuls restent tels quels."""
    if not re.fullmatch(r"\{\w+\}", template):
        template = _VAR.sub(lambda m: m.group(0) if m.group(2) or m.group(1) == "home" else f"{{{m.group(1)}|url}}",
                            template)
    return _fill(template, ctx)


def _launch(argv: list[str], dry: bool, wait: bool = False) -> None:
    if dry:
        print("  [dry-run]", argv)
    elif not shutil.which(argv[0]):
        return
    elif wait:
        subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    else:
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)


def _focus_fills(cfg: dict) -> bool:
    """Sur certains bureaux, mettre une fenêtre en focus la met déjà en plein écran."""
    b = desktop.get(cfg)
    return bool(b and b.focus_is_fullscreen)


def execute(match: Match, cfg: dict, dry_run: bool = False, env: context.Context | None = None,
            tab: dict | None = None) -> str:
    """Lance la commande et renvoie la phrase à prononcer.

    env : contexte courant (fenêtres, fenêtre active, onglets). Sans lui, comportement de base.
    tab : onglet déjà identifié (par « va sur X »), pour ne pas le rechercher une seconde fois.
    """
    cmd, lang = match.command, match.lang
    msgs = MSG[lang]
    slots = _with_selection(match, env)
    if slots is None:
        fileops.STATUS["failed"] = True
        return msgs["no_selection"]
    match = replace(match, slots=slots)
    what = str(match.slots.get("what", ""))
    if (cmd.builtin == "attach" or str(cmd.builtin).startswith("fs_")) and attach.SELECTED.search(what):
        said = attach.SELECTED.search(what)[0]
        try:
            if attach.COPIED.search(said) and attach.holding() and memory.last() and memory.exists(memory.last()):
                picked = [memory.last()]
            else:
                picked = attach.selected(cfg, dry_run, env)
        except windows.WindowError as e:
            print(f"  ! {e.detail}")
            fileops.STATUS["failed"] = True
            return _err_msg(e, msgs)
        rest = attach.SELECTED.sub("cela", what, count=1)
        copy_only = cmd.builtin == "fs_copy" and rest == "cela"   # « copie le fichier sélectionné » : sans destination
        if not picked or len(picked) > 1 and not copy_only:
            fileops.STATUS["failed"] = True
            return msgs["one_file" if picked else "no_selection"]
        memory.remember(picked[-1])
        attach.hold()
        if copy_only:
            fileops.clear()
            fileops.STATUS["failed"] = False
            name = picked[0].name if len(picked) == 1 else msgs["files"].format(count=len(picked))
            return msgs["copied_file"].format(name=name)
        match = replace(match, slots={**match.slots, "what": rest})
    ctx = {**_context(lang), **match.slots}

    for hook in BEFORE:   # une extension prend la commande en charge, ou laisse faire (None)
        said = hook(match, cfg, dry_run, env, msgs)
        if said is not None:
            return said

    if cmd.builtin == "select_text":
        return _select_text(match, cfg, dry_run, env, msgs)

    if cmd.builtin in ("selection_copy", "selection_read"):
        return _selection(cmd.builtin, lang, dry_run, msgs, cmd)

    if cmd.builtin == "channel":
        channel = _channel(str(match.slots["what"]), env)
        if not channel:
            return msgs["no_target"].format(target=match.slots["what"])
        url = f"https://www.twitch.tv/{channel.lower()}"
        if _in_twitch_tab(match, channel, url, cfg, dry_run, env):
            pass
        elif not _into_blank_tab(url, None, cfg, dry_run, env):
            if dry_run:
                print("  [dry-run]", ["xdg-open", url])
            else:
                subprocess.Popen(["xdg-open", url], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
        return _fill(cmd.say[lang], {**ctx, "channel": channel})

    if cmd.builtin == "site":
        return _open_site(match, str(match.slots["what"]), cfg, dry_run, env, msgs)

    if cmd.builtin == "minimize":
        return _minimize(str(match.slots.get("app", "")), cfg, dry_run, env, lang, msgs)

    if cmd.builtin == "site_search":
        return _site_search(match, cfg, dry_run, env, msgs)

    if cmd.builtin == "attach":   # aucune extension n'a pris le fichier : nulle part où le déposer
        fileops.STATUS["failed"] = True
        return msgs["no_dropzone"]

    if cmd.builtin == "search_clear":
        return _clear_search(lang, cfg, dry_run, msgs)

    if cmd.builtin == "test_notification":
        if not shutil.which("notify-send"):
            return msgs["missing"].format(prog="notify-send")
        _notify("Athena", ["Notification de test" if lang == "fr" else "Test notification"], dry_run)
        return ""

    if cmd.builtin == "fullscreen_here":
        return _fullscreen_here(cfg, dry_run, env, lang, msgs)

    if cmd.builtin == "type_text":
        if not env or not env.active:
            return msgs["no_active"]
        if env.kinds and env.kinds[0] not in situation.kinds(env):   # « ouvre le terminal puis tape … » : pas encore là
            return msgs["no_focus"]
        try:   # jamais suivi d'Entrée : on relit avant de valider
            windows.window_action_wid("focus", env.active["wid"], dry_run, cfg)
            windows.type_text(str(match.slots["text"]), cfg, dry_run)
        except windows.WindowError as e:
            print(f"  ! {e.detail}")
            return _err_msg(e, msgs)
        return ""

    if cmd.builtin == "page_type":
        what = str(match.slots.get("what", ""))
        if cmd.engine == "chat":
            if env and env.active_app in situation.APPS["chat"]:   # la messagerie a déjà le curseur sur son champ
                try:
                    windows.type_text(str(match.slots["text"]), cfg, dry_run)
                except windows.WindowError as e:
                    print(f"  ! {e.detail}")
                    fileops.STATUS["failed"] = True
                    return _err_msg(e, msgs)
                return ""
            what = "chat"
        return _page_type(str(match.slots["text"]), what, cfg, dry_run, env, lang, msgs)

    if cmd.builtin == "page_replace":
        return _page_replace(str(match.slots["old"]), str(match.slots.get("new", "")), dry_run, env, lang, msgs)

    if cmd.builtin == "page_clear":
        return _page_replace("", "", dry_run, env, lang, msgs, str(match.slots.get("what", "")))

    if cmd.id == "window.close" and env and env.active:   # « ferme la vidéo » : pas une fenêtre de ce nom
        said = _close_media(str(match.slots.get("app", "")), cfg, dry_run, env, lang, msgs)
        if said is not None:
            return said

    if cmd.builtin == "close_others":
        return _close_others(str(match.slots.get("app", "")), cfg, dry_run, env, lang, msgs)

    if cmd.builtin == "right_click":
        return _right_click(str(match.slots.get("what", "")), lang, cfg, dry_run, env)

    if cmd.builtin == "page_goback":
        if env and env.active_app and browser.named(env.active_app) is not None:
            return web.run("page_back", "", lang, dry_run, cfg)
        if dry_run:
            print("  [dry-run]", ["playerctl", "previous"])
        elif not shutil.which("playerctl"):
            return msgs["missing"].format(prog="playerctl")
        else:
            subprocess.run(["playerctl", "previous"], stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        return ""

    if cmd.id == "media.play" and env and env.active_app and browser.named(env.active_app) is not None and not dry_run:
        state = web.play()
        if state == "press":   # une vraie touche : Firefox l'accepte comme un geste de votre part
            try:
                windows.keys("Return", cfg)
                time.sleep(0.5)
                state = web.play()
            except windows.WindowError as e:
                print(f"  ! {e.detail}")
        if state:
            return "" if state == "ok" else msgs["autoplay"]
        # pas de lecteur sur la page : le lecteur du système, comme d'habitude

    if str(cmd.builtin).startswith("video_"):
        # « avance », sans durée, pendant une vidéo : 10 secondes
        seconds = parse_duration(tokenize(str(match.slots.get("what", "")))[1]) or (0 if "what" in match.slots else 10)
        return _video(cmd.builtin.removeprefix("video_"), seconds, cfg, dry_run, env, msgs,
                      button=bool({"bouton", "button"} & set(tokenize(match.phrase)[1])))

    # devant une application (Ludodex…), « clique sur X » et « l'onglet X » visent ses boutons, pas la page derrière
    app = env.active_app if env and env.active and browser.named(env.active_app) is None else ""
    if app:
        what = str(match.slots.get("what") or match.slots.get("tab") or match.slots.get("target") or "")
        said = None
        if cmd.builtin == "page_click":
            said = appui.click(env.active, app, what, lang, cfg, dry_run)
        elif cmd.id == "browser.tab.goto" or (cmd.builtin == "goto" and set(tokenize(what)[1][:1]) & appui.TYPES):
            said = appui.click(env.active, app, what, lang, cfg, dry_run, strict=False)
        if said is not None:
            return said

    if str(cmd.builtin).startswith("page_"):
        if env and env.backend and not env.browser_windows():
            return msgs["no_browser"]
        return web.run(cmd.builtin, str(match.slots.get("what", "")), lang, dry_run, cfg)

    if cmd.builtin == "fs_open":   # devant une liste de fichiers, « le dossier X » est celui de la page
        spoken = str(match.slots.get("what", ""))
        local = _LOCAL.sub("", spoken)
        if local != spoken:        # « … de l'ordinateur » : le dossier de la machine, où qu'on soit
            match = Match(cmd, lang, {"what": local}, match.score, match.phrase)
        elif env and env.active and browser.named(env.active_app) is not None:
            said = _on_page(spoken, cfg, env, lang, "file") if not dry_run else None
            if said is not None:
                return said
        elif env and env.active and "files" in situation.kinds(env):   # d'abord dans le dossier affiché
            title = re.split(r"\s[-—–]\s", str(env.active.get("title", "")))[0].strip()
            base = fileops.shown_dir(title, cfg["search_roots"])
            if base and fileops.open_below(spoken, base, dry_run):
                fileops.STATUS["failed"] = False
                return ""

    if cmd.builtin == "file_nth":
        title = str(env.active.get("title", "")) if env and env.active and "files" in situation.kinds(env) else ""
        base = fileops.shown_dir(re.split(r"\s[-—–]\s", title)[0].strip(), cfg["search_roots"]) if title else None
        path = base and fileops.nth(base, str(match.slots["what"]), cmd.engine == "dir", dry_run)
        fileops.STATUS["failed"] = not path
        if not base:
            return msgs["no_shown"]
        return msgs["opened"].format(name=path.name) if path else msgs["short_folder"]

    if cmd.builtin == "file_open_named" and not dry_run:   # « ouvre le fichier X » : affiché devant vous ?
        said = _on_page(str(match.slots.get("query", "")), cfg, env, lang, "file")
        if said is not None:
            return said

    if str(cmd.builtin).startswith(("fs_", "sys_")):
        return fileops.run(cmd.builtin, _here(cmd.builtin, str(match.slots.get("what", "")), env), cfg, lang, dry_run,
                           show=lambda found: _show_results(found, lang, dry_run),
                           notify=lambda title, lines: _notify(title, lines, dry_run))

    if cmd.builtin == "app_open" and env:   # tourne en arrière-plan, sans fenêtre : on la réaffiche
        said = _show_background(str(ctx.get("app", "")), cfg, dry_run, env, lang)
        if said:
            return said

    if cmd.builtin == "app_open":   # « ouvre youtube » : pas une application, mais un onglet ou un marque-page ?
        spoken = str(ctx.get("app", ""))
        if (env and env.page_next) or browser.split_suffix(spoken)[1] is not None or not resolve_app(spoken, cfg.get("app_aliases"), min_score=0.9):   # une ressemblance passe après
            said = _open_page(match, spoken, cfg, dry_run, env, msgs)
            if said:
                return said

    for name, spec in cmd.slots.items():
        if spec.get("type") == "app" and name in ctx:
            app = resolve_app(str(ctx[name]), cfg.get("app_aliases"))
            if not app:
                said = _on_page(str(ctx[name]), cfg, env, lang) if not dry_run else None
                if said is not None:
                    return said
                if cmd.builtin == "app_open" and fileops.media_request(str(ctx[name])):   # « lance la vidéo de X »
                    return fileops.run("fs_media", str(ctx[name]), cfg, lang, dry_run,
                                       show=lambda found: _show_results(found, lang, dry_run),
                                       notify=lambda title, lines: _notify(title, lines, dry_run))
                return msgs["no_app"].format(app=ctx[name])
            ctx[name] = app.removesuffix(".desktop")

    for name, spec in cmd.slots.items():
        if spec.get("resolve") == "browser_tab" and name in ctx:
            problem = _resolve_tab(name, ctx, env, tab)
            if problem:
                if cmd.id == "browser.tab.goto" and problem[0] == "no_tab":   # un onglet dessiné DANS la page
                    said = _page_tab(str(ctx[name]), ctx.get("browser_key") or "", cfg, dry_run, env, lang)
                    if said is not None:
                        return said
                return msgs[problem[0]].format(app=problem[1])
        if spec.get("split_contact") and name in ctx:   # « jules bonjour ça va » -> contact + message
            contact, message = windows.split_contact(str(ctx[name]), cfg.get(spec["split_contact"]) or {})
            if not contact:
                return msgs["no_contact"]
            if not message:   # « Quel message ? » : la phrase suivante, sans « Athena », est ce message
                said, slot = str(ctx[name]), name
                fileops._ask("dictate", lang, DICTATE_SECONDS, run=lambda text: execute(
                    replace(match, slots={**match.slots, slot: f"{said} {text}"}), cfg, dry_run, env))
                return msgs["no_message"]
            ctx["contact"], ctx["message"] = contact, message
            continue
        if spec.get("map") and name in ctx:
            known = windows.resolve_mapped(windows.without_place(str(ctx[name])), cfg.get(spec["map"]) or {},
                                           strict=bool(spec.get("known_only")))
            if known is None:   # écrire : jamais à un nom deviné
                return msgs["no_contact"]
            ctx[name] = known

    for name, spec in cmd.slots.items():   # choix fermés définis dans la commande : jamais de valeur devinée
        if spec.get("values") and name in ctx:
            known = windows.resolve_mapped(str(ctx[name]), spec["values"], strict=True)
            if known is None:
                return msgs["no_choice"].format(value=ctx[name])
            ctx[name] = known

    if "browser" in ctx:   # « … dans brave » ; "" = « le navigateur »
        ctx["browser_key"] = browser.named(str(ctx["browser"])) or ""

    steps = (cmd.by_app.get(env.active_app) if env and cmd.by_app else None) or cmd.steps
    if steps:
        for pre in cmd.before:
            _launch([_fill(a, ctx) for a in pre], dry_run, wait=True)
        return _run_steps(steps, ctx, cfg, dry_run, msgs, env) or (_fill(cmd.say[lang], ctx) if lang in cmd.say else "")

    argv: list[str] | None = None
    if cmd.builtin == "terminal":
        de = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()  # le terminal du bureau d'abord
        first = [t for k, ts in DESKTOP_TERMINALS.items() if k in de for t in ts]
        term = cfg.get("terminal") or next((t for t in first + TERMINALS if shutil.which(t)), None)
        if not term:
            return msgs["no_term"]
        argv = [term]
    elif cmd.builtin == "app_open":
        app = str(ctx["app"])
        w = windows.match_window(env.windows, [app, app.split(".")[-1]], fuzzy=False) if env else None
        if w and cfg.get("open_focuses_existing", True):  # déjà ouverte : on y passe au lieu de la relancer
            try:
                windows.window_action_wid("focus", w["wid"], dry_run, cfg)
            except windows.WindowError as e:
                print(f"  ! {e.detail}")
                return _err_msg(e, msgs)
            return msgs["focused"].format(app=context.pretty(w))
        argv = ["gtk-launch", app]
        ctx["app"] = display_name(app)   # à l'oral, « itch » et non « io.itch.itch »
    elif str(cmd.builtin).startswith("stream_") and \
            set(tokenize(str(ctx.get("source", "musique")))[1]) & player.MUSIC:
        found = player.music(player.players())
        if not found:
            fileops.STATUS["failed"] = True
            return msgs["no_stream"]
        if not player.volume(cmd.builtin.removeprefix("stream_"), found, int(ctx.get("level", 0)), dry_run):
            fileops.STATUS["failed"] = True
            return msgs["failed"]
    elif str(cmd.builtin).startswith("stream_"):
        title = str((env.active or {}).get("title", "")) if env else ""
        found = audio.select(str(ctx["source"]), audio.streams(), cfg, title)
        if not found and env and _tab_named(str(ctx["source"]), [w for w in env.windows if browser.identify(str(w.get("app_id", "")))]):
            # la fenêtre porte ce nom, le flux celui du live : sans doute possible s'il n'y en a qu'un au navigateur
            playing = [s for s in audio.streams() if s["playing"] and (browser.identify(s["binary"]) or browser.identify(s["app"]))]
            found = playing if len(playing) == 1 else []
        in_page = False
        if cmd.builtin == "stream_unmute" and env and env.browser_windows():
            words = set(tokenize(str(ctx["source"]))[1]) - STOP
            site = next((w for w in words if w in ("twitch", "youtube")), "")
            if words <= audio.GENERIC | {"twitch", "youtube", "page"}:   # « … de Discord » : pas la page
                if dry_run:
                    print("  [dry-run] son du lecteur de la page", site)
                else:
                    in_page = web.unmute(site)
        tabbed = False
        if cmd.builtin == "stream_unmute" and not dry_run:
            words = set(tokenize(str(ctx["source"]))[1]) - STOP - audio.GENERIC - {"page", "onglet"}
            tabbed = web.tab_sound(False, words=sorted(w for w in words if not browser.identify(w)))
        elif cmd.builtin == "stream_mute":
            # le système retient « muet » par application : couper le flux d'un onglet couperait tout Firefox
            for stream in list(found):
                key = browser.identify(stream["binary"]) or browser.identify(stream["app"])
                if not key or browser.get(key).engine != "gecko":
                    continue
                if dry_run:
                    print("  [dry-run] son de l'onglet coupé :", stream["title"])
                elif not web.tab_sound(True, title=stream["title"]):
                    print("  ! onglet non coupé seul (extension Athena à recharger ?) : tout Firefox le sera")
                    continue
                found.remove(stream)
                tabbed = True
        if not found and not in_page and not tabbed:
            tab = _tab_named(str(ctx["source"]), env.tabs) if env and cmd.id == "stream.mute" else None
            if tab and "browser.tab.mute_named" in env.commands:   # le flux ne porte pas ce nom, mais l'onglet si
                other = replace(match, command=env.commands["browser.tab.mute_named"], slots={"tab": tab["title"]})
                return execute(other, cfg, dry_run, env, tab=tab)
            return msgs["no_stream"]
        if not audio.apply(cmd.builtin.removeprefix("stream_"), found, int(ctx.get("level", 0)), dry_run):
            return msgs["failed"]
    elif cmd.builtin == "fullscreen":
        try:
            windows.window_action("focus", windows.expand_targets(str(ctx["app"]), cfg), cfg, dry_run)
            if not _focus_fills(cfg):
                windows.keys("F11", cfg, dry_run)
        except windows.WindowError as e:
            print(f"  ! {e.detail}")
            return _err_msg(e, msgs)
    elif cmd.builtin == "app_quit":
        name = str(ctx["app"])
        item = tray.find(name, env.tray, cfg) if env else None
        if item:
            return _fill(cmd.say[lang], {**ctx, "app": item["name"]}) if tray.quit_app(item, dry_run) \
                else msgs["no_quit"].format(app=item["name"])
        try:   # pas d'icône : on ferme sa fenêtre (même garde-fous que « ferme X »)
            windows.window_action("close", windows.expand_targets(name, cfg), cfg, dry_run)
        except windows.WindowError as e:
            print(f"  ! {e.detail}")
            return _err_msg(e, msgs)
    elif cmd.builtin == "describe_background":
        if not env or not env.background:
            return msgs["no_background"]
        ctx["apps"] = ", ".join(i["name"] for i in env.background)
    elif cmd.builtin == "goto":
        return _goto(match, ctx, cfg, dry_run, env, msgs)
    elif cmd.builtin in ("describe_windows", "describe_active", "describe_tabs"):
        if not env or not env.windows:
            return msgs["no_context"]
        if cmd.builtin == "describe_windows":
            ctx["windows"] = ", ".join(context.pretty(w) for w in env.visible)
        elif cmd.builtin == "describe_active":
            if not env.active:
                return msgs["no_active"]
            ctx["active"] = context.pretty(env.active)
            print(f"  fenêtre active : {env.active.get('title', '')}")
        else:
            if not env.browser_windows() and not env.tabs:
                return msgs["no_browser"]
            if not env.tabs:
                return msgs["no_tab"]
            ctx["count"] = len(env.tabs)
            _notify("Onglets" if lang == "fr" else "Tabs",
                    [f"{i}. {t['title'][:70]}" for i, t in enumerate(env.tabs, 1)], dry_run)
    elif cmd.builtin in ("bookmark_open", "bookmark_search"):
        spoken, wanted = browser.split_suffix(str(ctx["name"]))
        marks = bookmarks.search(spoken, bookmarks.load(wanted or ""))
        if not marks:
            return msgs["no_bookmark"]
        ctx.update(count=len(marks), first=marks[0]["title"][:60])
        if cmd.builtin == "bookmark_search":
            files.remember(marks)
            _show_bookmarks(marks, lang, dry_run)
        else:
            argv = _url_argv(marks[0]["url"], wanted)
    elif cmd.builtin == "bookmark_list":
        marks = bookmarks.load()
        if not marks:
            return msgs["no_bookmarks"]
        ctx["count"] = len(marks)
        files.remember(marks[-8:][::-1])   # les derniers ajoutés
        _show_bookmarks(marks[-8:][::-1], lang, dry_run)
    elif cmd.builtin == "web_search":
        url = (cfg.get("search_engines") or {}).get(cmd.engine) or (cfg.get("search_engines") or {}).get("default")
        argv = ["xdg-open", url.replace("{q}", quote_plus(str(ctx["query"])))]
    elif cmd.builtin in ("file_search", "file_open_named"):
        found = files.search(str(ctx["query"]), cfg.get("search_roots") or ["~"], budget=float(cfg.get("search_timeout", 4)))
        if not found:
            return msgs["no_file"]
        memory.remember(found[0])
        if cmd.builtin == "file_search":
            files.remember(found)
            ctx.update(count=len(found), first=found[0].name)
            _show_results(found, lang, dry_run)
        else:
            argv = ["xdg-open", str(found[0])]
            ctx["first"] = found[0].name
    elif cmd.builtin == "content_search":
        try:
            hits = files.content_search(str(ctx["query"]), cfg.get("search_roots") or ["~"],
                                        timeout=2 * float(cfg.get("search_timeout", 4)))
        except FileNotFoundError:
            return msgs["no_rg"]
        if not hits:
            return msgs["no_file"]
        files.remember([h[0] for h in hits])
        memory.remember(hits[0][0])
        ctx.update(count=len(hits), first=hits[0][0].name)
        _show_results([h[0] for h in hits], lang, dry_run, [f"l.{h[1]} : {h[2][:80]}" for h in hits])
    elif cmd.builtin in ("file_open", "file_reveal"):
        if not files.has_recent():
            return msgs["no_recent"]
        path = files.recall(int(ctx["n"]))
        if not path:
            return msgs["no_nth"].format(n=ctx["n"])
        if isinstance(path, dict):   # résultat d'une recherche de marque-pages
            if cmd.builtin == "file_reveal":
                return msgs["no_recent"]
            argv = ["xdg-open", path["url"]]
            ctx["first"] = path["title"][:60]
        else:
            argv = ["xdg-open", str(path if cmd.builtin == "file_open" else path.parent)]
            ctx["first"] = path.name
            memory.remember(path)
    elif cmd.builtin == "browser":  # navigateur par défaut du système
        r = subprocess.run(["xdg-settings", "get", "default-web-browser"], capture_output=True, text=True) \
            if shutil.which("xdg-settings") else None
        desktop = r.stdout.strip() if r and r.returncode == 0 else ""
        argv = ["gtk-launch", desktop.removesuffix(".desktop")] if desktop else ["xdg-open", "https://duckduckgo.com"]
    elif cmd.exec:
        argv = _for_player([_fill(a, ctx) for a in cmd.exec], env)
    # builtin "say" (heure, date…) : rien à lancer

    if argv and argv[-1].startswith(bookmarks.SCHEMES) \
            and _into_blank_tab(argv[-1], browser.named(argv[0]), cfg, dry_run, env):
        argv = None                     # chargée dans l'onglet vide : rien d'autre à ouvrir
    if argv:
        for pre in cmd.before:  # ex. « mets le volume à 30 » lève d'abord le mode muet
            pre = [_fill(a, ctx) for a in pre]
            if dry_run:
                print("  [dry-run]", pre)
            elif shutil.which(pre[0]):
                subprocess.run(pre, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
        if dry_run:
            print("  [dry-run]", argv)
        elif not shutil.which(argv[0]):
            return msgs["missing"].format(prog=argv[0])
        elif cmd.wait:
            r = subprocess.run(argv, capture_output=True, timeout=20)
            if r.returncode:
                return msgs["failed"]
        else:
            subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    return _fill(cmd.say[lang], ctx) if lang in cmd.say else ""


def _run_steps(steps: list[dict], ctx: dict, cfg: dict, dry: bool, msgs: dict,
               env: context.Context | None = None) -> str:
    """Enchaîne focus / keys / type / wait. S'arrête (sans rien taper) si le focus échoue."""
    import time

    current: list[str] = []  # cibles du dernier focus (pour expect_title)
    try:
        for step in steps:
            (op, arg), = step.items()
            if op == "browser_ensure":
                _ensure_browser(ctx, env, cfg, dry)
                continue
            if op == "focus" and arg == "@browser":
                current = _focus_browser(ctx, env, cfg, dry)
                continue
            if op in ("run", "open"):   # commandes utilisateur : un programme ou une adresse
                argv = [_fill(a, ctx) for a in arg] if op == "run" else ["xdg-open", _fill_url(str(arg), ctx)]
                if not dry and not shutil.which(argv[0]):
                    return msgs["missing"].format(prog=argv[0])
                _launch(argv, dry)
            elif op == "wait":
                time.sleep(0 if dry else float(arg))
            elif op in ("focus", "close", "pin", "hide") and arg == "@active":  # la fenêtre active (contexte)
                if not env or not env.active:
                    raise windows.WindowError("no_active", "aucune fenêtre active")
                windows.window_action_wid(op, env.active["wid"], dry, cfg)
            elif op in ("close", "pin", "hide"):  # « ferme firefox et console » : une action par cible
                first_error = None
                for part in _SPLIT_TARGETS.split(_fill(arg, ctx)):
                    targets = windows.expand_targets(part, cfg)
                    current = targets
                    try:
                        windows.window_action(op, targets, cfg, dry)
                    except windows.WindowError as e:
                        item = tray.find(part, env.background, cfg) if env and op == "close" and e.code == "no_focus" else None
                        if item and tray.quit_app(item, dry):
                            continue  # on traite quand même les autres cibles
                        print(f"  ! {part} : {e.detail}")
                        first_error = first_error or e
                if first_error:
                    raise first_error
            elif op == "focus":
                targets: list[str] = []
                for t in [arg] if isinstance(arg, str) else arg:
                    targets += windows.expand_targets(_fill(t, ctx), cfg)
                targets = list(dict.fromkeys(targets))
                current = targets
                windows.focus(targets, cfg, dry)
            elif op == "keys":
                windows.keys(_fill(arg, ctx), cfg, dry)
            elif op == "browser_open":
                _browser_open(arg, ctx, env, cfg, dry)
            elif op == "mute_tab":
                keys = browser.mute_keys(ctx["active_browser"])
                if not keys:
                    raise windows.WindowError("no_mute", "pas de raccourci", app=browser.get(ctx["active_browser"]).name)
                windows.keys(keys, cfg, dry)
            elif op == "type":
                windows.type_text(_fill(arg, ctx), cfg, dry)
            elif op == "type_prefix":
                windows.type_prefix(_fill(arg, ctx), cfg, dry)
            elif op == "switch_tab":
                title = _fill(arg, ctx)
                if ctx.get("active_browser") == "firefox" and not ctx.get("tab_cycle") and not dry \
                        and web.activate(ctx.get("tab_url", ""), title):   # l'extension : sans touches ni devinette
                    # avant d'agir au clavier (fermer), on vérifie quand même la fenêtre visée
                    ctx["tab_done"] = not any("keys" in s for s in steps)
                else:
                    _switch_tab(title, ctx, current, cfg, dry)
            elif op == "expect_title":
                if ctx.get("tab_cycle") or ctx.get("tab_done"):
                    continue          # déjà vérifié pendant le parcours des onglets
                windows.wait_title(current, _fill(arg, ctx), dry, cfg=cfg)
            else:
                raise ValueError(f"étape inconnue : {op}")
    except windows.WindowError as e:
        print(f"  ! {e.detail}")
        return _err_msg(e, msgs)
    return ""


def _resolve_tab(name: str, ctx: dict, env: context.Context | None, known: dict | None) -> tuple[str, str] | None:
    """Trouve l'onglet désigné et remplit ctx. Renvoie (code d'erreur, application) en cas d'échec.

    Si le navigateur ouvert ne donne pas la liste de ses onglets, on les parcourra au clavier (`tab_cycle`).
    """
    spoken, wanted = browser.split_suffix(str(ctx[name]))
    wanted = wanted or ctx.get("browser_key") or ""
    live = bool(env and env.windows)
    running = [k for k, _ in env.browser_windows(wanted)] if live else []
    if live and not running:
        return ("not_open", browser.get(wanted).name) if wanted else ("no_browser", "")
    tabs = env.tabs if live else browser.open_tabs([wanted] if wanted else None)
    tabs = [t for t in tabs if not wanted or t.get("browser", wanted) == wanted]
    tab = known or browser.resolve_tab(spoken, tabs)
    if tab:
        key = tab.get("browser") or wanted or (running[0] if running else "firefox")
        mine = [t for t in tabs if t.get("browser", key) == key]
        ctx.update({"tab_url": tab.get("url", ""), name: tab["title"], f"{name}_pos": tab.get("pos", 0), "browser_key": key,
                    f"{name}_alone": int(len({t["window"] for t in mine}) <= 1), "tab_count": len(mine)})
        return None
    listed = {t.get("browser") for t in tabs}
    blind = [k for k in running if k not in listed and browser.get(k).engine != "gecko"]
    if not blind:
        return "no_tab", ""
    ctx.update({name: spoken, "browser_key": blind[0], "tab_cycle": 1})
    return None


def _page_tab(spoken: str, wanted: str, cfg: dict, dry: bool, env: context.Context | None, lang: str) -> str | None:
    """Aucun onglet du navigateur ne porte ce nom : l'onglet, le bouton ou le lien de la page affichée ; None sinon."""
    spoken, named = browser.split_suffix(spoken)
    found = env.target_browser(named or wanted) if env and env.windows else None
    if not found or browser.get(found[0]).engine != "gecko":   # la page lue est celle de l'extension Firefox
        return None
    words = [w for w in tokenize(spoken)[1] if w not in STOP]
    # comme pour `_on_page` : pas de ressemblance approximative, rien ne dit que la demande visait la page
    hit = web.best_item(words, [x for x in web.items() if x["kind"] == ""], least=0.85 if len(words) >= 2 else 2)
    if not hit:
        return None
    if dry:
        print("  [dry-run] onglet de la page :", hit["label"][:80])
        return web.MSG[lang]["clicked"]
    try:
        windows.window_action_wid("focus", found[1]["wid"], dry, cfg)
    except windows.WindowError as e:
        print(f"  ! {e.detail}")
    return web.click_item(hit, lang, cfg)


def _focus_browser(ctx: dict, env: context.Context | None, cfg: dict, dry: bool) -> list[str]:
    """Met au premier plan le navigateur visé ; renvoie son app_id (pour les vérifications de titre)."""
    wanted = ctx.get("browser_key") or ""
    found = env.target_browser(wanted) if env and env.windows else None
    if not found and ctx.get("would_launch"):   # dry-run : la fenêtre n'existe pas, rien à mettre au premier plan
        key = wanted or browser.default_key() or "firefox"
        ctx.update(active_browser=key, tabmod=browser.tab_modifier(key))
        return list(browser.get(key).ids)
    if found:
        key, w = found
        targets = [str(w["app_id"]).lower()]
        windows.window_action_wid("focus", w["wid"], dry, cfg)
    elif env and env.windows:
        raise windows.WindowError("not_open" if wanted else "no_browser", "navigateur pas ouvert",
                                  app=browser.get(wanted).name if wanted else "")
    else:   # pas de liste de fenêtres : au mieux
        key = wanted or browser.default_key() or "firefox"
        targets = list(browser.get(key).ids)
        windows.focus(targets, cfg, dry)
    ctx.update(active_browser=key, tabmod=browser.tab_modifier(key))
    return targets


def _ensure_browser(ctx: dict, env: context.Context | None, cfg: dict, dry: bool) -> None:
    """Aucun navigateur ouvert : lance celui demandé (ou par défaut) et attend sa fenêtre."""
    wanted = ctx.get("browser_key") or ""
    if not env or not env.backend or env.browser_windows(wanted):
        return
    key = wanted or browser.default_key() or "firefox"
    exe = next((x for x in browser.get(key).bins if shutil.which(x)), None)
    if not exe:
        return
    if dry:
        print("  [dry-run]", [exe])
        ctx["would_launch"] = True
        return
    subprocess.Popen([exe], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    env.windows = context.wait_browser(cfg, key).windows


def _browser_open(what: str, ctx: dict, env: context.Context | None, cfg: dict, dry: bool) -> None:
    """Nouvel onglet / fenêtre / fenêtre privée : par la ligne de commande, sinon au clavier."""
    wanted = ctx.get("browser_key") or ""
    found = env.target_browser(wanted) if env and env.windows else None
    key = found[0] if found else wanted or browser.default_key() or "firefox"
    argv = browser.open_argv(key, what)
    if argv:
        if dry:
            print("  [dry-run]", argv)
        else:
            subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
        return
    ctx["browser_key"] = key
    _focus_browser(ctx, env, cfg, dry)
    windows.keys({"tab": "ctrl+t", "window": "ctrl+n", "private": "ctrl+shift+n"}[what], cfg, dry)


def _switch_tab(title: str, ctx: dict, current: list[str], cfg: dict, dry: bool) -> None:
    """Affiche l'onglet `title`, puis vérifie que c'est le bon (sinon WindowError).

    1. par sa position (Alt+n ou Ctrl+n, n ≤ 8) : fiable, ne dépend pas de la barre d'adresse ;
    2. sinon / si le titre ne suit pas, selon le navigateur : barre d'adresse « % titre » (Gecko) ou
       recherche d'onglets Ctrl+Maj+A (Chromium) ;
    3. navigateur sans liste d'onglets : on les parcourt un à un.
    Rien n'est jamais validé sans que le titre de la fenêtre corresponde.
    """
    import time

    key = ctx["active_browser"]
    engine = browser.get(key).engine
    if ctx.get("tab_cycle"):
        return _cycle_tabs(title, ctx, current, cfg, dry)

    def confirmed() -> bool:
        try:
            windows.wait_title(current, title, dry, timeout=float(cfg.get("tab_switch_timeout", 1.5)), cfg=cfg)
            return True
        except windows.WindowError:
            return False

    pos = int(ctx.get("tab_pos") or 0)
    if 1 <= pos <= 8 and ctx.get("tab_alone", 1):
        windows.keys(f"{ctx['tabmod']}+{pos}", cfg, dry)
        if confirmed():
            return
    if engine == "gecko" or key in ("chrome", "chromium", "brave", "edge"):
        windows.keys("ctrl+l" if engine == "gecko" else "ctrl+shift+a", cfg, dry)
        time.sleep(0 if dry else 0.2)
        query = title[:50].rstrip()
        windows.type_prefix(f"% {query}" if engine == "gecko" else query, cfg, dry)
        time.sleep(0 if dry else 0.8)
        windows.keys("Return", cfg, dry)
        if confirmed():
            return
        if engine == "gecko":
            windows.keys("Down", cfg, dry)   # la ligne « Aller à l'onglet » n'était pas présélectionnée
            windows.keys("Return", cfg, dry)
            if confirmed():
                return
        windows.keys("Escape", cfg, dry)     # on referme la barre : rien d'autre ne doit partir
    if engine != "gecko":
        return _cycle_tabs(title, ctx, current, cfg, dry, exact=True)
    raise windows.WindowError("no_match", f"impossible d'afficher l'onglet « {title[:40]} »")


def _cycle_tabs(wanted: str, ctx: dict, current: list[str], cfg: dict, dry: bool, exact: bool = False) -> None:
    """Ctrl+PageDown (commun à tous les navigateurs) jusqu'au titre voulu, au plus un tour complet.

    exact : `wanted` est le titre de l'onglet ; sinon ce sont les mots dits, qui doivent TOUS y figurer.
    """
    import time

    if dry:
        print(f"  [dry-run] parcours des onglets jusqu'à « {wanted[:40]} »")
        return

    def title() -> str:
        w = windows._backend(cfg).find(current) if windows._backend(cfg) else None
        return str((w or {}).get("title", ""))

    def found(t: str) -> bool:
        if exact:
            clean = lambda x: strip_accents(windows.without_counter(x).lower())
            return clean(t).startswith(clean(wanted)[:40])
        page = re.sub(r"\s[-—–]\s[^-—–]*$", "", t)   # sans « — Nom du navigateur »
        return browser.best_tab(wanted, [{"title": page, "url": ""}])[1] >= 1.0

    start = title()
    if not start:
        raise windows.WindowError("no_match", "titre de fenêtre indisponible")
    if found(start):
        return
    known = int(ctx.get("tab_count") or 0)
    for _ in range(known or 40):
        before = title()
        windows.keys("ctrl+pagedown", cfg, dry)
        end = time.monotonic() + 0.4
        while title() == before and time.monotonic() < end:
            time.sleep(0.05)
        now = title()
        if found(now):
            return
        if not known and now == start:
            break
    raise windows.WindowError("no_match", f"aucun onglet « {wanted[:40]} »")


def _err_msg(e: windows.WindowError, msgs: dict) -> str:
    m = msgs[e.code]
    return m.format(app=e.app) if "{app}" in m else m


def _show_background(spoken: str, cfg: dict, dry: bool, env: context.Context, lang: str) -> str | None:
    """Réaffiche l'application d'arrière-plan désignée ; None s'il n'y en a pas (ou si elle ne répond pas)."""
    item = tray.find(spoken, env.background, cfg)
    if not item or not tray.show(item, dry):
        return None
    return f"J'ouvre {item['name']}" if lang == "fr" else f"Opening {item['name']}"


def _into_blank_tab(url: str, wanted: str | None, cfg: dict, dry: bool, env: context.Context | None) -> bool:
    """Si l'onglet affiché du navigateur visé est vide, y charge `url`. False : à ouvrir normalement."""
    import time

    found = env.target_browser(wanted or "") if env and env.windows else None
    if not found or not browser.is_blank_title(found[1].get("title", "")):
        return False
    typing = False
    try:
        windows.window_action_wid("focus", found[1]["wid"], dry, cfg)
        time.sleep(0 if dry else 0.3)
        windows.keys("ctrl+l", cfg, dry)
        typing = True
        time.sleep(0 if dry else 0.2)
        try:
            windows.type_text(url, cfg, dry)
        except windows.WindowError:           # caractère impossible à taper (AltGr) : presse-papiers
            if not shutil.which("wl-copy") or not windows._paste(url, cfg, dry):
                raise
        time.sleep(0 if dry else 0.3)
        windows.keys("Delete", cfg, dry)      # retire la complétion automatique proposée après l'adresse
        windows.keys("Return", cfg, dry)
        return True
    except (windows.WindowError, OSError, subprocess.SubprocessError) as e:
        print(f"  ! onglet vide non réutilisé : {e}")
        if typing:
            try:
                windows.keys("Escape", cfg, dry)
            except windows.WindowError:
                pass
        return False


def _url_argv(url: str, wanted: str | None) -> list[str]:
    """Ouvre `url` dans le navigateur nommé, sinon dans le navigateur par défaut."""
    exe = next((x for x in browser.get(wanted).bins if shutil.which(x)), None) if wanted else None
    return [exe or "xdg-open", url]


def _shown_folder(env: context.Context | None) -> str:
    """Le dossier affiché par le gestionnaire de fichiers, s'il est l'un des dossiers principaux (le titre ne
    donne que son nom : un autre dossier serait deviné)."""
    if not env or not env.active or "files" not in situation.kinds(env):
        return ""
    name = re.split(r"\s[-—–]\s", str(env.active.get("title", "")))[0].strip()
    return next((p.name for p in fileops.xdg_dirs().values() if p.name.lower() == name.lower()), "")


def _here(builtin: str, what: str, env: context.Context | None) -> str:
    """Devant un dossier, « crée un dossier X », « copie … ici » et « liste les fichiers » le visent."""
    folder = _shown_folder(env)
    if not folder:
        return what
    if builtin == "fs_list" and not what:
        return folder
    if builtin in ("fs_copy", "fs_move"):
        return re.sub(r"\s+(?:ici|here)$", f" dans {folder}", what)
    if builtin in ("fs_mkdir", "fs_touch") and not re.search(r"\s(?:dans|in)\s", what):
        return f"{what} {'dans'} {folder}"
    return what


def _fullscreen_here(cfg: dict, dry: bool, env: context.Context | None, lang: str, msgs: dict) -> str:
    """La vidéo si on en regarde une (touche F), sinon la fenêtre active."""
    if not env or not env.active:
        return msgs["no_active"]
    kinds = env.kinds or situation.kinds(env)
    video = "video" in kinds or env.active_app in _PLAYERS
    # après « va sur youtube », la fenêtre à viser est celle du navigateur, pas l'ancienne
    target = env.active
    if "browser" in kinds and browser.named(env.active_app) is None and (found := env.target_browser()):
        target = found[1]
    try:
        windows.window_action_wid("focus", target["wid"], dry, cfg)
        if video:
            windows.keys("f", cfg, dry)
        elif not _focus_fills(cfg):
            windows.keys("F11", cfg, dry)
    except windows.WindowError as e:
        print(f"  ! {e.detail}")
        return _err_msg(e, msgs)
    return "Plein écran" if lang == "fr" else "Full screen"


_MEDIA = {"video", "videos", "film", "image", "photo"}


def _close_media(spoken: str, cfg: dict, dry: bool, env: context.Context, lang: str, msgs: dict) -> str | None:
    """« ferme la vidéo [X] » : le lecteur, la visionneuse de la page (son bouton « Fermer ») ou l'onglet vidéo.
    None : ce n'est pas un média, ou une fenêtre porte bien ce nom."""
    words = [w for w in tokenize(spoken)[1] if w not in STOP]
    if not words or words[0] not in _MEDIA or windows.match_window(env.windows, windows.expand_targets(spoken, cfg)):
        return None
    name = words[1:]
    in_browser = browser.named(env.active_app) is not None
    players = [w for w in env.visible if context.app_key(w) in _PLAYERS]
    target = env.active if in_browser or env.active_app in _PLAYERS else None
    if not target:   # devant autre chose : le seul lecteur ouvert, sinon le navigateur
        found = env.target_browser()
        target = players[0] if len(players) == 1 else found[1] if found and not players else None
    if not target:
        return msgs["no_focus"]
    title = browser.page_title(str(target.get("title", "")))
    if name and web.likeness(name, title) < 0.82:   # un autre nom que ce qui est affiché : on ne ferme rien
        return msgs["no_target"].format(target=spoken)
    try:
        if context.app_key(target) in _PLAYERS:
            windows.window_action_wid("close", target["wid"], dry, cfg)
            return MEDIA_CLOSED[lang]
        viewer = any(v.search(title) for v in VIEWERS)
        if not viewer and "video" not in situation.kinds(context.Context(windows=[target], active=target)):
            return msgs["no_video"]
        windows.window_action_wid("focus", target["wid"], dry, cfg)
        if viewer:   # une visionneuse dans la page se ferme sans quitter l'onglet
            return web.run("page_click", "bouton fermer", lang, dry, cfg)
        windows.keys("ctrl+w", cfg, dry)
    except windows.WindowError as e:
        print(f"  ! {e.detail}")
        return _err_msg(e, msgs)
    return MEDIA_CLOSED[lang]


def _minimize(spoken: str, cfg: dict, dry: bool, env: context.Context | None, lang: str, msgs: dict) -> str:
    """Masque la fenêtre nommée (toutes celles de l'application), sinon la fenêtre active."""
    if not env or not env.windows:
        return msgs["no_context"]
    if spoken:
        found = windows.match_windows(env.windows, windows.expand_targets(spoken, cfg))
        if not found:
            return msgs["not_open"].format(app=spoken)
    elif env.active:
        found = [env.active]
    else:
        return msgs["no_active"]
    try:
        for w in found:
            if not w.get("hidden"):   # « hide » bascule : sur une fenêtre masquée, il la réafficherait
                windows.window_action_wid("hide", w["wid"], dry, cfg)
    except windows.WindowError as e:
        print(f"  ! {e.detail}")
        return _err_msg(e, msgs)
    return "Fenêtre réduite" if lang == "fr" else "Window minimized"


def _close_others(keep: str, cfg: dict, dry: bool, env: context.Context | None, lang: str, msgs: dict) -> str:
    """Ferme les fenêtres visibles sauf celles nommées (sans nom : sauf la fenêtre active)."""
    if not env or not env.windows:
        return msgs["no_context"]
    spared: set = set()
    if keep:
        for part in _SPLIT_TARGETS.split(keep):
            found = windows.match_windows(env.windows, windows.expand_targets(part, cfg))
            if not found:   # un nom mal entendu ne doit pas faire tout fermer
                return msgs["not_open"].format(app=part)
            spared |= {w["wid"] for w in found}
    elif env.active:
        spared = {env.active["wid"]}
    else:
        return msgs["no_active"]
    closed = 0
    try:
        for w in env.visible:
            if w["wid"] not in spared:
                windows.window_action_wid("close", w["wid"], dry, cfg)
                closed += 1
    except windows.WindowError as e:
        print(f"  ! {e.detail}")
        return _err_msg(e, msgs)
    return f"{closed} fenêtres fermées" if lang == "fr" else f"{closed} windows closed"


def _goto_bookmark(match: Match, spoken: str, cfg: dict, dry: bool, env: context.Context | None, msgs: dict) -> str:
    """« va sur X » sans fenêtre ni onglet : le marque-page qui contient TOUS les mots dits."""
    return _open_bookmark(match, spoken, cfg, dry, env) or msgs["no_target"].format(target=spoken)


def _channel(spoken: str, env: context.Context | None) -> str:
    """Le nom de la chaîne : celle d'un onglet, d'un marque-page ou de vos noms qui ressemble ; sinon les mots collés."""
    said = "".join(re.sub(r"[^a-z0-9]", "", w) for w in tokenize(spoken)[1] if w not in STOP)
    pages = [*(env.tabs if env else []), *bookmarks.load("")]
    known = [m[1] for p in pages if (m := re.search(r"twitch\.tv/(\w{3,25})(?:$|[/?])", str(p.get("url", ""))))]
    known += list(vocabulary.read())
    close = max(((SequenceMatcher(None, said, c.lower()).ratio(), c) for c in known), default=(0, ""))
    if said and close[0] >= 0.75:
        return close[1]
    return said if len(said) >= 3 else ""


def _in_twitch_tab(match: Match, channel: str, url: str, cfg: dict, dry: bool, env: context.Context | None) -> bool:
    """Passe par l'onglet Twitch ouvert : clic sur la chaîne si la page la montre, sinon son adresse dans cet onglet."""
    host = lambda t: urlparse(str(t.get("url", ""))).netloc.lower().removeprefix("www.")
    tabs = [t for t in env.tabs if host(t) == "twitch.tv"] if env and env.windows else []
    if not tabs or "browser.tab.goto" not in env.commands:
        return False
    tab = min(tabs, key=lambda t: len(t["url"]))
    goto = Match(env.commands["browser.tab.goto"], match.lang, {"tab": tab["title"]}, 1.0, match.phrase)
    execute(goto, cfg, dry, env, tab=tab)
    if dry:
        print("  [dry-run] onglet Twitch :", url)
        return True
    time.sleep(0.5)
    squeeze = lambda t: re.sub(r"[^a-z0-9]", "", strip_accents(t.lower()))
    shown = [x for x in web.items() if squeeze(x["label"]).startswith(squeeze(channel))]
    if shown:
        web.click_item(min(shown, key=lambda x: len(x["label"])), match.lang, safe=True)
        if not fileops.STATUS["failed"]:
            return True
    return web.navigate(url)


def _open_site(match: Match, spoken: str, cfg: dict, dry: bool, env: context.Context | None, msgs: dict) -> str:
    """L'onglet ou le marque-page du site X. L'adresse prime sur le titre : « ludodex.fr » avant « GitHub - …/Ludodex »."""
    name, wanted = browser.split_suffix(spoken)
    query = [w for w in tokenize(name)[1] if w not in STOP]
    squeezed = "".join(query)   # « ludo dex » -> ludodex

    def on_host(item: dict) -> bool:
        return bool(squeezed) and squeezed in re.sub(r"[^a-z0-9]", "", urlparse(item.get("url", "")).netloc.lower())

    tabs = [t for t in env.tabs if not wanted or t.get("browser", wanted) == wanted] if env and env.windows else []
    marks = bookmarks.load(wanted or "")
    tab = min((t for t in tabs if on_host(t)), key=lambda t: len(t["url"]), default=None)
    mark = min((m for m in marks if on_host(m)), key=lambda m: len(m["url"]), default=None)
    if not tab and not mark:   # aucune adresse ne porte ce nom : le titre
        best, score = browser.best_tab(name, tabs)
        tab = best if score >= 1.0 else None
        mark = next(iter(bookmarks.search(name, marks, limit=1, min_score=1.0)), None)
    if tab and env and "browser.tab.goto" in env.commands:
        sub = Match(env.commands["browser.tab.goto"], match.lang, {"tab": tab["title"]}, 1.0, match.phrase)
        return execute(sub, cfg, dry, env, tab=tab)
    if not mark:
        return msgs["no_target"].format(target=spoken)
    argv = _url_argv(mark["url"], wanted)
    if not _into_blank_tab(mark["url"], wanted, cfg, dry, env):
        if dry:
            print("  [dry-run]", argv)
        else:
            subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    title = mark["title"][:60]
    return f"J'ouvre {title}" if match.lang == "fr" else f"Opening {title}"


def _for_player(argv: list[str], env: context.Context | None) -> list[str]:
    """Sans précision, playerctl vise le premier lecteur venu (souvent un Firefox déjà en pause). La pause vaut
    pour tous ; le reste vise le lecteur affiché, s'il y en a un."""
    if argv[:1] != ["playerctl"]:
        return argv
    if argv[1:] == ["pause"]:
        return ["playerctl", "-a", "pause"]
    app = env.active_app.lower().split(".")[-1] if env and env.active_app else ""
    return ["playerctl", "-p", f"{app},%any", *argv[1:]] if app in _PLAYERS else argv


def _press_player(pause: bool, cfg: dict) -> bool:
    """Le bouton « Lecture » ou « Pause » d'une page sans vidéo ; False si elle n'en montre pas."""
    words = [(x, tokenize(x["label"])[1]) for x in web.items() if x["kind"] == ""]
    # « Lecture ou pause » convient aux deux ; « Liste de lecture » n'est pas un bouton de lecture
    hits = [x for x, have in words if have and ("pause" in have if pause else have[0] in ("play", "lecture", "ecouter"))]
    if not hits:
        return False
    web.click_item(min(hits, key=lambda x: len(x["label"])), "fr", cfg, safe=True)
    return not fileops.STATUS["failed"]


def _video(action: str, seconds: int, cfg: dict, dry: bool, env: context.Context | None, msgs: dict,
           button: bool = False) -> str:
    """La vidéo de la page ; sans page, le lecteur du système. action : play, pause, start, to, forward, back."""
    pause = action == "pause"
    to = {"start": 0, "to": seconds}.get(action)
    by = {"forward": seconds, "back": -seconds}.get(action)
    if action in ("play", "pause"):
        argv = ["playerctl", action]
    else:
        argv = ["playerctl", "position", str(to) if to is not None else f"{abs(by)}{'+' if by > 0 else '-'}"]
    argv = _for_player(argv, env)
    found = env.target_browser("") if env and env.windows else None
    if env and env.active_app.lower().split(".")[-1] in _PLAYERS:
        found = None   # vous regardez un lecteur vidéo : ne pas commander la page derrière
    if found and not dry:
        state = web.video(pause, to, by)
        if state == "press":
            try:
                windows.window_action_wid("focus", found[1]["wid"], dry, cfg)
                windows.keys("space", cfg, dry)
                time.sleep(0.5)
                state = web.video(pause, to, by)
            except windows.WindowError as e:
                print(f"  ! {e.detail}")
        shown = bool(env.active) and browser.named(env.active_app) is not None
        # radio, podcast : le bouton de la page, même derrière une autre fenêtre si c'est un bouton qu'on demande
        if state == "none" and (shown or button) and action in ("play", "pause") and _press_player(pause, cfg):
            return ""
        if state == "none" and shown:
            return msgs["no_video"]   # devant Firefox : ne pas lancer la musique à la place
        if state and state != "none":
            if state == "ok":
                where = "en pause" if pause else "en lecture" if action == "play" else (
                    f"à {to // 60}:{to % 60:02d}" if to is not None else f"{by:+d} s")
                print(f"  vidéo de la page : {where}")
            return "" if state == "ok" else msgs["autoplay"]
    if dry:
        print("  [dry-run]", argv)
    elif not shutil.which(argv[0]):
        return msgs["missing"].format(prog=argv[0])
    else:
        print("  pas de vidéo lue dans la page : lecteur du système")
        subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
    return ""


def _right_click(what: str, lang: str, cfg: dict, dry: bool, env: context.Context | None) -> str:
    """Devant une application : ses éléments ; sinon la page du navigateur. Sans nom : le menu de ce qui a le focus."""
    if not what:
        try:
            windows.keys("shift+F10", cfg, dry)
        except windows.WindowError as e:
            print(f"  ! {e.detail}")
        return ""
    if env and env.active and browser.named(env.active_app) is None:
        return appui.click(env.active, env.active_app, what, lang, cfg, dry, right=True)
    found = env.target_browser("") if env and env.windows else None
    if env and env.backend and not found:
        return web.MSG[lang]["no_ext"]
    return web.run("page_click", what, lang, dry, cfg, right=found[1] if found else {})


def _page_type(text: str, what: str, cfg: dict, dry: bool, env: context.Context | None, lang: str, msgs: dict) -> str:
    """Place le curseur dans un champ de la page affichée, puis tape ; jamais suivi d'Entrée."""
    fileops.STATUS["failed"] = True
    if not env or not env.active:
        return msgs["no_active"]
    window = env.active
    if browser.named(env.active_app) is None:   # la page du navigateur, comme pour « clique sur … »
        if "chat" in situation.kinds(env):   # le « champ message » est alors celui de la messagerie
            return web.MSG[lang]["page"]
        found = env.target_browser()
        if not found:
            return msgs["no_browser"]
        window = found[1]
    if dry:
        print(f"  [dry-run] champ « {what} » : {text}")
        fileops.STATUS["failed"] = False
        return ""
    target = web.field(what)
    if not target:
        return web.MSG[lang]["none"].format(what=what or ("de champ" if lang == "fr" else "a field"))
    try:
        windows.window_action_wid("focus", window["wid"], dry, cfg)
        if window is not env.active:
            time.sleep(0.5)   # la fenêtre doit avoir le clavier avant qu'on tape
        web.click_item(target, lang, cfg)
        if fileops.STATUS["failed"]:
            return web.MSG[lang]["gone"]
        web.select_field(target)
        windows.type_text(text, cfg, dry)
    except windows.WindowError as err:
        fileops.STATUS["failed"] = True
        print(f"  ! {err.detail}")
        return _err_msg(err, msgs)
    return ""


def _page_replace(old: str, new: str, dry: bool, env: context.Context | None, lang: str, msgs: dict,
                  what: str = "") -> str:
    fileops.STATUS["failed"] = True
    if env and env.active and browser.named(env.active_app) is None:
        if "chat" in situation.kinds(env):
            return web.MSG[lang]["page"]
        if not env.target_browser():
            return msgs["no_browser"]
    if dry:
        print(f"  [dry-run] remplacer « {old} » par « {new} »")
        fileops.STATUS["failed"] = False
        return ""
    item = web.field(what) if what else None
    state = "none" if what and not item else web.replace(old, new, item)
    if state != "ok":
        missing = old or what or ("de texte à effacer" if lang == "fr" else "any text to clear")
        return web.MSG[lang]["none"].format(what=missing) if state == "none" else web.MSG[lang]["no_ext"]
    fileops.STATUS["failed"] = False
    return ""


def _on_page(spoken: str, cfg: dict, env: context.Context | None, lang: str, kind: str = "") -> str | None:
    """Ce nom est affiché dans la page devant vous : on clique dessus. Sans ressemblance approximative ici,
    car rien ne dit que la demande visait la page."""
    if not env or not env.page or browser.named(env.active_app or "-") is None:
        return None
    words = [w for w in tokenize(spoken)[1] if w not in STOP]
    named = words[next((i for i, w in enumerate(words) if w not in _SORTS), len(words)):]   # « la vidéo X » : X
    pool = [x for x in env.page if x["kind"] == kind] if kind else env.page
    hit = None
    for ws in (words, named):
        # un nom de plusieurs mots ne tombe pas là par hasard : « protocole » peut désigner « Protocol »
        hit = hit or web.best_item(ws, pool, least=0.85 if len(ws) >= 2 else 2)
    return web.click_item(hit, lang, cfg, safe=kind == "file") if hit else None


# les commandes où « la sélection » désigne un TEXTE (jamais un fichier à déplacer ou à supprimer)
TAKES_TEXT = ["web_search", "site_search", "content_search", "type_text", "page_type"]
TAKES_TEXT_IDS = ["web.search"]   # la même chose, par début d'identifiant


def _with_selection(match: Match, env: context.Context | None) -> dict | None:
    """Les valeurs, « la sélection » remplacée par le texte sélectionné ; None s'il n'y en a pas."""
    cmd, slots = match.command, dict(match.slots)
    if cmd.builtin not in TAKES_TEXT and not cmd.id.startswith(tuple(TAKES_TEXT_IDS)):
        return slots
    for name, value in slots.items():
        if not isinstance(value, str):
            continue
        searched = "search" in f"{cmd.id} {cmd.builtin}" and value.strip().lower() in selection.THIS
        searched = searched or value.strip().lower() in selection.BARE
        copied = selection.COPIED.search(value)
        if not copied and not searched and not selection.NAMED.search(value):
            continue
        text = selection.pasted() if copied else selection.get()
        if not text:
            return None
        if env and env.active_app in situation.APPS["terminal"] or cmd.builtin != "type_text":
            text = " ".join(text.split())   # un retour à la ligne validerait la commande ou enverrait le message
        slots[name] = text if searched and not copied else (selection.COPIED if copied else selection.NAMED).sub(lambda _: text, value)
    return slots


def _selection(builtin: str, lang: str, dry: bool, msgs: dict, cmd) -> str:
    text = selection.get()
    if not text:
        fileops.STATUS["failed"] = True
        return msgs["no_selection"]
    if builtin == "selection_read":
        return text[:600]
    if dry:
        print(f"  [dry-run] copie de {len(text)} caractères")
    elif not selection.copy(text):
        fileops.STATUS["failed"] = True
        return msgs["missing"].format(prog="wl-copy")
    return cmd.say[lang]


# sans moyen de lire le texte : les touches, à partir du curseur
_AT_CURSOR = {"word": ("ctrl+Left", "ctrl+shift+Right"), "paragraph": ("ctrl+Up", "ctrl+shift+Down")}


def _select_text(match: Match, cfg: dict, dry: bool, env: context.Context | None, msgs: dict) -> str:
    """Sélectionne le mot, la phrase ou le paragraphe désigné : page (extension), application (accessibilité), touches."""
    unit, spoken = match.command.engine, str(match.slots.get("what", ""))
    if not env or not env.active:
        return msgs["no_active"]
    app = env.active_app
    in_page = browser.named(app) is not None
    blocks = web.texts() if in_page else appui.texts(env.active, app)
    if in_page and blocks is None:
        fileops.STATUS["failed"] = True
        return msgs["no_ext"]
    if blocks:
        found = textpick.pick(blocks, unit, spoken)
        if not found:
            fileops.STATUS["failed"] = True
            return msgs["no_text"]
        i, start, end = found
        text = blocks[i]["text"][start:end]
        print(f"  sélection : « {text[:60]} »" + ("…" if len(text) > 60 else ""))
        if dry:
            return ""
        if in_page:
            text = web.select_text(blocks[i], i, start, end)
        elif not appui.select_text(env.active, app, i, start, end, text):
            text = ""
        if not text:
            fileops.STATUS["failed"] = True
            return msgs["no_text"]
        selection.show(text)
        return ""
    if spoken or unit not in _AT_CURSOR or app in situation.APPS["terminal"]:
        fileops.STATUS["failed"] = True
        return msgs["unreadable"]
    try:
        for combo in _AT_CURSOR[unit]:
            windows.keys(combo, cfg, dry)
    except windows.WindowError as e:
        print(f"  ! {e.detail}")
        return _err_msg(e, msgs)
    return ""


def _site_search(match: Match, cfg: dict, dry: bool, env: context.Context | None, msgs: dict) -> str:
    """« … sur la page » : par le champ de recherche affiché."""
    query = str(match.slots["query"])
    if env and env.backend and not env.browser_windows():
        return msgs["no_browser"]
    said = _fill(match.command.say[match.lang], {"query": query})
    if dry:
        print("  [dry-run] recherche dans la page :", query)
        return said
    found = web.search(query)
    fileops.STATUS["failed"] = found != "ok"
    return said if found == "ok" else msgs["no_field" if found == "none" else "no_ext"]


_CLEAR = re.compile(r"(?i)^(effacer|fermer) la recherche|^(clear|close) search")


def _clear_search(lang: str, cfg: dict, dry: bool, msgs: dict) -> str:
    """Le bouton « Effacer la recherche » de la page ; sinon la page d'avant, si elle montre des résultats."""
    if dry:
        print("  [dry-run] retirer la recherche")
        return ""
    button = next((x for x in web.items() if _CLEAR.search(x["label"])), None)
    if button:
        return web.click_item(button, lang, cfg)
    title = str(web.request({"action": "scroll", "to": "none"})[1] or {})
    if re.search(r"(?i)search|recherche|results\?|- youtube", title):
        web.run("page_back", "", lang, dry, cfg)
        return ""
    return msgs["no_search"]


def _open_page(match: Match, spoken: str, cfg: dict, dry: bool, env: context.Context | None, msgs: dict) -> str | None:
    """L'onglet ouvert, sinon le marque-page, qui contient TOUS les mots dits ; None s'il n'y en a pas."""
    name, wanted = browser.split_suffix(spoken)
    if env and env.windows and "browser.tab.goto" in env.commands:
        tab, score = browser.best_tab(name, [t for t in env.tabs if not wanted or t.get("browser", wanted) == wanted])
        if tab and score >= 1.0:
            sub = Match(env.commands["browser.tab.goto"], match.lang, {"tab": tab["title"]}, 1.0, match.phrase)
            return execute(sub, cfg, dry, env, tab=tab)
    return _open_bookmark(match, spoken, cfg, dry, env)


def _open_bookmark(match: Match, spoken: str, cfg: dict, dry: bool, env: context.Context | None) -> str | None:
    """Ouvre le marque-page dans le navigateur nommé, sinon celui qu'on vient de lancer (`prefer`)."""
    name, wanted = browser.split_suffix(spoken)
    wanted = wanted or (env.just_opened if env else None)
    marks = bookmarks.search(name, bookmarks.load(wanted or ""), limit=1, min_score=1.0)
    if not marks:
        return None
    argv = _url_argv(marks[0]["url"], wanted)
    if _into_blank_tab(marks[0]["url"], wanted, cfg, dry, env):
        pass
    elif dry:
        print("  [dry-run]", argv)
    else:
        subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    title = marks[0]["title"][:60]
    return f"J'ouvre le marque-page {title}" if match.lang == "fr" else f"Opening the bookmark {title}"


def _show_bookmarks(marks: list[dict], lang: str, dry: bool) -> None:
    _notify("Marque-pages" if lang == "fr" else "Bookmarks",
            [f"{i}. {m['title'][:70]}" for i, m in enumerate(marks, 1)], dry)


def _tab_named(spoken: str, tabs: list[dict]) -> dict | None:
    """Le seul onglet dont le titre ou l'adresse contient ce nom, espaces ignorés (« jimmy boy » -> JimmyBoy)."""
    name = "".join(w for w in tokenize(spoken)[1] if w not in STOP | audio.GENERIC | {"onglet", "chaine", "tab"})
    if len(name) < 4:
        return None
    hits = [t for t in tabs if name in "".join(tokenize(f"{t.get('title', '')} {t.get('url', '')}")[1])]
    return hits[0] if len(hits) == 1 else None


def _notify(title: str, lines: list[str], dry: bool) -> None:
    print("\n".join("  " + l for l in lines))
    if shutil.which("notify-send") and not dry:
        subprocess.Popen(["notify-send", "-a", "Athena", "-t", "15000", title, "\n".join(lines)],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def _show_results(found: list, lang: str, dry: bool, extras: list[str] | None = None) -> None:
    """Liste numérotée dans la console et en notification (pour « ouvre le deuxième »)."""
    home = os.path.expanduser("~")
    lines = [f"{i}. {p.name}  —  {str(p.parent).replace(home, '~', 1)}" + (f"\n    {extras[i - 1]}" if extras else "")
             for i, p in enumerate(found, 1)]
    _notify("Résultats" if lang == "fr" else "Results", lines, dry)


def _goto(match: Match, ctx: dict, cfg: dict, dry: bool, env: context.Context | None, msgs: dict) -> str:
    """« va sur X » : X est une application ouverte, le titre d'une fenêtre ou un onglet de navigateur."""
    spoken = str(ctx["target"])
    try:
        if env and env.windows:
            if not windows.match_window(env.windows, windows.expand_targets(spoken, cfg)):
                said = _show_background(spoken, cfg, dry, env, match.lang)   # avant un onglet au titre voisin
                if said:
                    return said
            found = context.resolve_target(spoken, env, cfg)
            if not found:
                wanted = browser.split_suffix(spoken)[1]
                blind = {k for k, _ in env.browser_windows(wanted or "")} - {t.get("browser") for t in env.tabs}
                if wanted is None or not blind or "browser.tab.goto" not in env.commands:
                    said = _on_page(spoken, cfg, env, match.lang) if not dry else None
                    if said is not None:
                        return said
                    live = _STREAM.match(spoken)   # « le stream de X » non affiché : sa chaîne, si Twitch est ouvert
                    if live and "web.channel" in env.commands \
                            and any("twitch.tv" in str(t.get("url", "")) for t in env.tabs):
                        sub = Match(env.commands["web.channel"], match.lang, {"what": live[1]}, 1.0, match.phrase)
                        return execute(sub, cfg, dry, env)
                    return _goto_bookmark(match, spoken, cfg, dry, env, msgs)
                sub = Match(env.commands["browser.tab.goto"], match.lang, {"tab": spoken}, 1.0, match.phrase)
                return execute(sub, cfg, dry, env)
            kind, obj = found
            if kind == "tab" and "browser.tab.goto" in env.commands:
                sub = Match(env.commands["browser.tab.goto"], match.lang, {"tab": obj["title"]}, 1.0, match.phrase)
                return execute(sub, cfg, dry, env, tab=obj)
            windows.window_action_wid("focus", obj["wid"], dry, cfg)
            return msgs["focused"].format(app=context.pretty(obj))
        windows.focus(windows.expand_targets(spoken, cfg), cfg, dry)  # aucune fenêtre connue : meilleur effort
        return msgs["focused"].format(app=spoken)
    except windows.WindowError as e:
        print(f"  ! {e.detail}")
        return _err_msg(e, msgs)
