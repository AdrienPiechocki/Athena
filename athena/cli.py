from __future__ import annotations

import argparse

from .commands import load_commands
from .config import load_config
from .engine import Engine
from . import context, models, tts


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
