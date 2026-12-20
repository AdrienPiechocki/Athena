"""Exécution des commandes. Jamais de shell : on passe une liste d'arguments."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from datetime import datetime
from urllib.parse import quote_plus

from . import browser, windows
from .apps import resolve_app
from .retrieval import Match

MSG = {
    "fr": {"no_app": "Je ne trouve pas l'application {app}", "missing": "Le programme {prog} est introuvable",
           "failed": "La commande a échoué", "no_term": "Aucun terminal trouvé",
           "no_focus": "Je ne trouve pas la fenêtre", "no_input": "Je ne peux pas envoyer de touches",
           "no_tab": "Je ne trouve pas cet onglet", "no_match": "Je ne trouve pas cet onglet"},
    "en": {"no_app": "I can't find the application {app}", "missing": "The program {prog} is missing",
           "failed": "The command failed", "no_term": "No terminal found",
           "no_focus": "I can't find the window", "no_input": "I can't send key presses",
           "no_tab": "I can't find that tab", "no_match": "I can't find that tab"},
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


def execute(match: Match, cfg: dict, dry_run: bool = False) -> str:
    """Lance la commande et renvoie la phrase à prononcer."""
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
            try:
                tab = browser.resolve_tab(str(ctx[name]))
            except (OSError, ValueError) as e:
                print(f"  ! session Firefox illisible : {e}")
                tab = None
            if not tab:
                return msgs["no_tab"]
            ctx[name] = tab["title"]
        if spec.get("map") and name in ctx:
            ctx[name] = windows.resolve_mapped(str(ctx[name]), cfg.get(spec["map"]) or {})

    if cmd.steps:
        return _run_steps(cmd.steps, ctx, cfg, dry_run, msgs) or (_fill(cmd.say[lang], ctx) if lang in cmd.say else "")

    argv: list[str] | None = None
    if cmd.builtin == "terminal":
        term = cfg.get("terminal") or next((t for t in TERMINALS if shutil.which(t)), None)
        if not term:
            return msgs["no_term"]
        argv = [term]
    elif cmd.builtin == "browser":  # navigateur par défaut du système
        r = subprocess.run(["xdg-settings", "get", "default-web-browser"], capture_output=True, text=True) \
            if shutil.which("xdg-settings") else None
        desktop = r.stdout.strip() if r and r.returncode == 0 else ""
        argv = ["gtk-launch", desktop.removesuffix(".desktop")] if desktop else ["xdg-open", "https://duckduckgo.com"]
    elif cmd.exec:
        argv = [_fill(a, ctx) for a in cmd.exec]
    # builtin "say" (heure, date…) : rien à lancer

    if argv:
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


def _run_steps(steps: list[dict], ctx: dict, cfg: dict, dry: bool, msgs: dict) -> str:
    """Enchaîne focus / keys / type / wait. S'arrête (sans rien taper) si le focus échoue."""
    import time

    current: list[str] = []  # cibles du dernier focus (pour expect_title)
    try:
        for step in steps:
            (op, arg), = step.items()
            if op == "wait":
                time.sleep(0 if dry else float(arg))
            elif op in ("focus", "close", "pin", "hide"):
                targets: list[str] = []
                for t in [arg] if isinstance(arg, str) else arg:
                    targets += windows.expand_targets(_fill(t, ctx), cfg)
                targets = list(dict.fromkeys(targets))
                current = targets
                windows.focus(targets, cfg, dry) if op == "focus" else windows.window_action(op, targets, cfg, dry)
            elif op == "keys":
                windows.keys(_fill(arg, ctx), cfg, dry)
            elif op == "type":
                windows.type_text(_fill(arg, ctx), cfg, dry)
            elif op == "type_prefix":
                windows.type_prefix(_fill(arg, ctx), cfg, dry)
            elif op == "expect_title":
                windows.wait_title(current, _fill(arg, ctx), dry)
            else:
                raise ValueError(f"étape inconnue : {op}")
    except windows.WindowError as e:
        print(f"  ! {e.detail}")
        return msgs[e.code]
    return ""
