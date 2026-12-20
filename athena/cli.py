from __future__ import annotations

import argparse

from .commands import load_commands
from .config import load_config
from .engine import Engine
import os
import shutil
import subprocess

from . import context, desktop, models, tts


def cmd_run(args, cfg, commands) -> int:
    paths = {}
    for lang in cfg["languages"]:
        p = models.find_model(lang, cfg)
        if not p:
            print(f"Modèle '{lang}' absent. Lancez : athena models download {lang}")
            continue
        paths[lang] = p
    if not paths:
        return 1
    from .speech import Listener

    device = int(args.device) if args.device and args.device.isdigit() else args.device
    listener = Listener(paths, device)
    engine = Engine(cfg, commands, args.dry_run, speaker=lambda t, l: (tts.speak(t, l), listener.flush()))
    print(f"Athena écoute ({', '.join(paths)}). Dites « Athena » puis votre commande. Ctrl+C pour quitter.")
    try:
        for texts in listener:
            engine.on_utterance(texts)
    except KeyboardInterrupt:
        print()
    return 0


def cmd_text(args, cfg, commands) -> int:
    if args.lang:
        cfg["languages"] = [args.lang]
    engine = Engine(cfg, commands, args.dry_run, speaker=tts.speak if args.speak else None)
    engine.run_command({l: args.phrase for l in cfg["languages"]})
    return 0


def cmd_commands(args, cfg, commands) -> int:
    for c in commands:
        for lang, phrases in c.phrases.items():
            if not args.lang or args.lang == lang:
                print(f"{c.id:<18} [{lang}] {phrases[0]}")
    return 0


DESKTOP_HINTS = {
    "KDE": "installez `kdotool` (paquet de votre distribution, AUR, ou `cargo install kdotool`)",
    "GNOME": "installez l'extension GNOME Shell « Window Calls » et activez-la",
}


def _wtype_accepted() -> bool | None:
    """Teste wtype avec un Shift appuyé puis relâché (sans effet visible). None si wtype est absent."""
    if not shutil.which("wtype"):
        return None
    return subprocess.run(["wtype", "-M", "shift", "-m", "shift"], capture_output=True).returncode == 0


def cmd_doctor(args, cfg, commands) -> int:
    """Ce qu'Athena voit de votre bureau et de vos outils (à lancer en premier sur un nouveau bureau)."""
    ok = lambda b: "oui" if b else "non"
    de = os.environ.get("XDG_CURRENT_DESKTOP", "?")
    print(f"session : {os.environ.get('XDG_SESSION_TYPE', '?')}   bureau : {de}")
    b = desktop.get(cfg)
    print(f"backend fenêtres : {b.name if b else 'AUCUN'}  (config desktop: {cfg.get('desktop')})")
    if b:
        wins = b.windows()
        active = b.active_id()
        print(f"  fenêtres vues : {len(wins)} ; fenêtre active : {'oui' if active is not None else 'non'} ; actions : {', '.join(b.caps)}")
        if not wins:
            print("  ! aucune fenêtre listée : l'outil répond-il ? (kdotool / extension Window Calls : voir README)")
    else:
        hint = next((h for k, h in DESKTOP_HINTS.items() if k in de.upper()), None)
        print(f"  → {hint}" if hint else "  → forcez `desktop:` ou définissez `window_focus_cmd` dans config.yaml")
    print("saisie de touches :")
    accepted = _wtype_accepted()
    print("  wtype    " + ("non" if accepted is None else "oui, accepté par le bureau" if accepted
                           else "présent mais REFUSÉ par ce bureau (pas de clavier virtuel) → utilisez ydotool"))
    for t in ("ydotool", "xdotool", "wl-copy"):
        print(f"  {t:<8} {ok(shutil.which(t))}")
    if not accepted and not shutil.which("ydotool") and not (shutil.which("xdotool") and os.environ.get("XDG_SESSION_TYPE") != "wayland"):
        print("  ! aucun outil de saisie utilisable : installez ydotool et lancez son démon (ydotoold)")
    print("autres :", ", ".join(f"{t}={ok(shutil.which(t))}" for t in
          ("notify-send", "rg", "espeak-ng", "pactl", "playerctl", "brightnessctl", "nmcli")))
    for lang in cfg["languages"]:
        print(f"modèle vocal {lang} : {'ok' if models.find_model(lang, cfg) else 'ABSENT (athena models download ' + lang + ')'}")
    return 0


def cmd_context(args, cfg, commands) -> int:
    env = context.gather(cfg)
    print(env.summary())
    for w in env.visible:
        mark = "*" if env.active and w.get("wid") == env.active.get("wid") else " "
        print(f" {mark} {w.get('wid'):>3}  {w.get('app_id')}  {w.get('title', '')[:60]}")
    for t in env.tabs:
        print(f"    onglet {t['pos']}: {t['title'][:60]}")
    return 0


def cmd_models(args, cfg, commands) -> int:
    for lang in args.langs:
        print("->", models.download(lang))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="athena", description="Commande vocale Linux (sans LLM).")
    sub = ap.add_subparsers(dest="cmd")
    p = sub.add_parser("run", help="écouter le micro (défaut)")
    p.add_argument("--dry-run", action="store_true", help="n'exécute rien, affiche seulement")
    p.add_argument("--device", help="périphérique audio (index ou nom)")
    p.set_defaults(fn=cmd_run)
    p = sub.add_parser("text", help="tester une phrase sans micro ni wakeword")
    p.add_argument("phrase")
    p.add_argument("--lang", choices=["fr", "en"])
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--speak", action="store_true")
    p.set_defaults(fn=cmd_text)
    p = sub.add_parser("commands", help="lister les commandes")
    p.add_argument("--lang", choices=["fr", "en"])
    p.set_defaults(fn=cmd_commands)
    p = sub.add_parser("doctor", help="diagnostic : bureau détecté, outils de saisie, modèles")
    p.set_defaults(fn=cmd_doctor)
    p = sub.add_parser("context", help="afficher le contexte vu par Athena (fenêtres, active, onglets)")
    p.set_defaults(fn=cmd_context)
    p = sub.add_parser("models", help="gérer les modèles vocaux")
    p.add_argument("action", choices=["download"])
    p.add_argument("langs", nargs="*", default=["fr", "en"], choices=["fr", "en"])
    p.set_defaults(fn=cmd_models)

    args = ap.parse_args(argv)
    if not args.cmd:
        args = ap.parse_args(["run"])
    return args.fn(args, load_config(), load_commands())


if __name__ == "__main__":
    raise SystemExit(main())
