"""Exécution des commandes. Jamais de shell : on passe une liste d'arguments."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from datetime import datetime
from urllib.parse import quote_plus

from . import browser, context, files, windows
from .apps import resolve_app
from .retrieval import Match

MSG = {
    "fr": {"no_app": "Je ne trouve pas l'application {app}", "missing": "Le programme {prog} est introuvable",
           "failed": "La commande a échoué", "no_term": "Aucun terminal trouvé",
           "no_focus": "Je ne trouve pas la fenêtre", "no_input": "Je ne peux pas envoyer de touches",
           "no_contact": "Je ne connais pas ce contact : ajoutez-le dans config.yaml", "no_message": "Quel message ?",
           "no_tab": "Je ne trouve pas cet onglet", "no_match": "Je ne trouve pas cet onglet",
           "no_file": "Je ne trouve aucun fichier", "no_rg": "ripgrep n'est pas installé", "no_recent": "Aucune recherche récente",
           "no_nth": "Il n'y a pas de résultat {n}",
           "no_active": "Aucune fenêtre active", "no_target": "Je ne trouve ni fenêtre ni onglet {target}",
           "no_firefox": "Firefox n'est pas ouvert", "ambiguous": "Il y a plusieurs fenêtres {app}, je n'y ai pas touché : dites « ferme cette fenêtre »", "no_context": "Je ne vois aucune fenêtre",
           "focused": "Je passe sur {app}"},
    "en": {"no_app": "I can't find the application {app}", "missing": "The program {prog} is missing",
           "failed": "The command failed", "no_term": "No terminal found",
           "no_focus": "I can't find the window", "no_input": "I can't send key presses",
           "no_contact": "I don't know that contact: add it to config.yaml", "no_message": "What message?",
           "no_tab": "I can't find that tab", "no_match": "I can't find that tab",
           "no_file": "I can't find any file", "no_rg": "ripgrep is not installed", "no_recent": "No recent search",
           "no_nth": "There is no result {n}",
           "no_active": "No active window", "no_target": "I can't find a window or tab {target}",
           "no_firefox": "Firefox is not open", "ambiguous": "There are several {app} windows, I left them alone: say \"close this window\"", "no_context": "I can't see any window",
           "focused": "Switching to {app}"},
}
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
_TAB_SUFFIX = context.TAB_SUFFIX
_SPLIT_TARGETS = re.compile(r"\s+(?:et|and)\s+|\s*,\s*")  # « firefox et console », « firefox, konsole »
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


def execute(match: Match, cfg: dict, dry_run: bool = False, env: context.Context | None = None) -> str:
    """Lance la commande et renvoie la phrase à prononcer.

    env : contexte courant (fenêtres, fenêtre active, onglets). Sans lui, comportement de base.
    """
    cmd, lang = match.command, match.lang
    msgs = MSG[lang]
    ctx = {**_context(lang), **match.slots}

    for name, spec in cmd.slots.items():
        if spec.get("type") == "app" and name in ctx:
            app = resolve_app(str(ctx[name]), cfg.get("app_aliases"))
            if not app:
                return msgs["no_app"].format(app=ctx[name])
            ctx[name] = app.removesuffix(".desktop")

    for name, spec in cmd.slots.items():
        if spec.get("resolve") == "firefox_tab" and name in ctx:
            if env and env.windows and not env.has_app("firefox"):
                return msgs["no_firefox"]
            ctx[name] = _TAB_SUFFIX.sub("", str(ctx[name])).strip() or ctx[name]   # « … dans firefox »
            try:  # liste d'onglets du contexte si disponible (évite une relecture), sinon fichier de session
                tab = browser.resolve_tab(str(ctx[name]), env.tabs if env and env.windows else None)
            except (OSError, ValueError) as e:
                print(f"  ! session Firefox illisible : {e}")
                tab = None
            if not tab:
                return msgs["no_tab"]
            ctx[name] = tab["title"]
            ctx[f"{name}_pos"] = tab.get("pos", 0)
            ctx[f"{name}_alone"] = 1 if len((env.tabs if env and env.windows else [])) == 0 or \
                len({t["window"] for t in (env.tabs if env and env.windows else [])}) <= 1 else 0
        if spec.get("split_contact") and name in ctx:   # « jules bonjour ça va » -> contact + message
            contact, message = windows.split_contact(str(ctx[name]), cfg.get(spec["split_contact"]) or {})
            if not contact:
                return msgs["no_contact"]
            if not message:
                return msgs["no_message"]
            ctx["contact"], ctx["message"] = contact, message
            continue
        if spec.get("map") and name in ctx:
            known = windows.resolve_mapped(str(ctx[name]), cfg.get(spec["map"]) or {}, strict=bool(spec.get("known_only")))
            if known is None:   # écrire : jamais à un nom deviné
                return msgs["no_contact"]
            ctx[name] = known

    steps = (cmd.by_app.get(env.active_app) if env and cmd.by_app else None) or cmd.steps
    if steps:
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
            if not env.tabs:
                return msgs["no_firefox"]
            ctx["count"] = len(env.tabs)
            _notify("Onglets" if lang == "fr" else "Tabs",
                    [f"{i}. {t['title'][:70]}" for i, t in enumerate(env.tabs, 1)], dry_run)
    elif cmd.builtin == "web_search":
        url = (cfg.get("search_engines") or {}).get(cmd.engine) or (cfg.get("search_engines") or {}).get("default")
        argv = ["xdg-open", url.replace("{q}", quote_plus(str(ctx["query"])))]
    elif cmd.builtin in ("file_search", "file_open_named"):
        found = files.search(str(ctx["query"]), cfg.get("search_roots") or ["~"], budget=float(cfg.get("search_timeout", 4)))
        if not found:
            return msgs["no_file"]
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
        ctx.update(count=len(hits), first=hits[0][0].name)
        _show_results([h[0] for h in hits], lang, dry_run, [f"l.{h[1]} : {h[2][:80]}" for h in hits])
    elif cmd.builtin in ("file_open", "file_reveal"):
        if not files.has_recent():
            return msgs["no_recent"]
        path = files.recall(int(ctx["n"]))
        if not path:
            return msgs["no_nth"].format(n=ctx["n"])
        argv = ["xdg-open", str(path if cmd.builtin == "file_open" else path.parent)]
        ctx["first"] = path.name
    elif cmd.builtin == "browser":  # navigateur par défaut du système
        r = subprocess.run(["xdg-settings", "get", "default-web-browser"], capture_output=True, text=True) \
            if shutil.which("xdg-settings") else None
        desktop = r.stdout.strip() if r and r.returncode == 0 else ""
        argv = ["gtk-launch", desktop.removesuffix(".desktop")] if desktop else ["xdg-open", "https://duckduckgo.com"]
    elif cmd.exec:
        argv = [_fill(a, ctx) for a in cmd.exec]
    # builtin "say" (heure, date…) : rien à lancer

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
            if op == "wait":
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
                    except windows.WindowError as e:  # on traite quand même les autres cibles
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
            elif op == "type":
                windows.type_text(_fill(arg, ctx), cfg, dry)
            elif op == "type_prefix":
                windows.type_prefix(_fill(arg, ctx), cfg, dry)
            elif op == "switch_tab":
                _switch_tab(_fill(arg, ctx), ctx, current, cfg, dry)
            elif op == "expect_title":
                windows.wait_title(current, _fill(arg, ctx), dry, cfg=cfg)
            else:
                raise ValueError(f"étape inconnue : {op}")
    except windows.WindowError as e:
        print(f"  ! {e.detail}")
        return _err_msg(e, msgs)
    return ""


def _switch_tab(title: str, ctx: dict, current: list[str], cfg: dict, dry: bool) -> None:
    """Affiche l'onglet `title` de Firefox, puis vérifie que c'est le bon (sinon WindowError).

    1. par sa position (Alt+n, n ≤ 8) : fiable, ne dépend pas de la barre d'adresse ;
    2. sinon / si le titre ne suit pas : barre d'adresse « % titre » (Entrée, puis ↓ Entrée si la ligne
       n'était pas présélectionnée) ;
    Rien n'est jamais validé sans que le titre de la fenêtre corresponde.
    """
    import time

    def confirmed() -> bool:
        try:
            windows.wait_title(current, title, dry, timeout=float(cfg.get("tab_switch_timeout", 1.5)), cfg=cfg)
            return True
        except windows.WindowError:
            return False

    pos = int(ctx.get("tab_pos") or 0)
    if 1 <= pos <= 8 and ctx.get("tab_alone", 1):
        windows.keys(f"alt+{pos}", cfg, dry)
        if confirmed():
            return
    windows.keys("ctrl+l", cfg, dry)
    time.sleep(0 if dry else 0.2)
    windows.type_prefix(f"% {title[:50].rstrip()}", cfg, dry)
    time.sleep(0 if dry else 0.8)
    windows.keys("Return", cfg, dry)
    if confirmed():
        return
    windows.keys("Down", cfg, dry)      # la ligne « Aller à l'onglet » n'était pas présélectionnée
    windows.keys("Return", cfg, dry)
    if confirmed():
        return
    windows.keys("Escape", cfg, dry)    # on referme la barre d'adresse : rien d'autre ne doit partir
    raise windows.WindowError("no_match", f"impossible d'afficher l'onglet « {title[:40]} »")


def _err_msg(e: windows.WindowError, msgs: dict) -> str:
    m = msgs[e.code]
    return m.format(app=e.app) if "{app}" in m else m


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
    """« va sur X » : X est une application ouverte, le titre d'une fenêtre ou un onglet Firefox."""
    spoken = str(ctx["target"])
    try:
        if env and env.windows:
            found = context.resolve_target(spoken, env, cfg)
            if not found:
                return msgs["no_target"].format(target=spoken)
            kind, obj = found
            if kind == "tab" and "firefox.tab.goto" in env.commands:
                sub = Match(env.commands["firefox.tab.goto"], match.lang, {"tab": obj["title"]}, 1.0, match.phrase)
                return execute(sub, cfg, dry, env)
            windows.window_action_wid("focus", obj["wid"], dry, cfg)
            return msgs["focused"].format(app=context.pretty(obj))
        windows.focus(windows.expand_targets(spoken, cfg), cfg, dry)  # sans CyberRealm : meilleur effort
        return msgs["focused"].format(app=spoken)
    except windows.WindowError as e:
        print(f"  ! {e.detail}")
        return _err_msg(e, msgs)
