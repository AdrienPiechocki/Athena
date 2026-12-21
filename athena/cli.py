from __future__ import annotations

import argparse

from .commands import load_commands, stamp
from .config import BOOKS, load_config
from . import appui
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
    guided = {l: models.guided_model(l, cfg) for l in paths}
    if not cfg["rnnlm"]:
        for lang, path in paths.items():
            paths[lang] = models.without_rnnlm(path)
            if guided[lang] == path:   # ne pas charger deux fois le même modèle
                guided[lang] = paths[lang]
    listener = Listener(paths, device, guided, end_silence=float(cfg["end_silence"]))
    engine = Engine(cfg, commands, args.dry_run, speaker=lambda t, l: (tts.speak(t, l), listener.flush()))
    listener.refine = engine.refine
    if not args.dry_run:
        appui.start_registry()   # les applications ouvertes ensuite se laissent lire (« clique sur … »)
    print(f"Athena écoute ({', '.join(paths)}). Dites « Athena » puis votre commande. Ctrl+C pour quitter.")
    try:
        seen = stamp()
        for texts in listener:
            if (now := stamp()) != seen:   # commandes modifiées dans l'interface : sans redémarrer
                seen = now
                fresh = load_config()
                cfg.update({book: fresh.get(book) or {} for book in BOOKS})
                engine.load(load_commands())
                print("Commandes rechargées.")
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


def cmd_ui(args, cfg, commands) -> int:
    from . import ui
    return ui.serve(cfg, args.port, open_browser=not args.no_browser)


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
    from . import layout
    lay = layout.current(cfg)
    print(f"clavier : {lay or 'inconnu'}" + ("   (ydotool tapera via le presse-papiers)" if lay != "us" else ""))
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
          ("notify-send", "rg", "gio", "espeak-ng", "pactl", "playerctl", "brightnessctl", "nmcli")))
    from . import web
    reply = web.request({"action": "scroll", "to": "none"})[1]
    print("extension Firefox :", "elle répond" if reply else "ne répond pas (athena browser install)")
    for lang in cfg["languages"]:
        print(f"modèle vocal {lang} : {'ok' if models.find_model(lang, cfg) else 'ABSENT (athena models download ' + lang + ')'}")
    return 0


def cmd_context(args, cfg, commands) -> int:
    env = context.gather(cfg)
    print(env.summary())
    for w in env.visible:
        mark = "*" if env.active and w.get("wid") == env.active.get("wid") else " "
        print(f" {mark} {w.get('wid'):>3}  {w.get('app_id')}  {w.get('title', '')[:60]}")
    for i in env.background:
        print(f"    arrière-plan : {i['name']}")
    for x in env.page[:40]:
        print(f"    page : {x['label'][:70]}")
    for t in env.tabs:
        print(f"    onglet {t.get('browser', '')} {t['pos']}: {t['title'][:60]}")
    return 0


def cmd_models(args, cfg, commands) -> int:
    for lang in args.langs:
        print("->", models.download(lang, args.large))
    return 0


def cmd_browser(args, cfg, commands) -> int:
    """Installer ou vérifier le lien avec Firefox (clics et défilement dans les pages)."""
    from . import web
    if args.action == "status":
        _, reply = web.request({"action": "scroll", "to": "none"})
        print("extension Firefox : " + ("elle répond" if reply else "ne répond pas (athena browser install)"))
        return 0 if reply else 1
    archive, source = web.install()
    print(f"""Hôte déclaré à Firefox. Il reste à ajouter l'extension, au choix :

  Essai (à refaire à chaque démarrage de Firefox) :
    about:debugging#/runtime/this-firefox → « Charger un module complémentaire temporaire… »
    → {source / 'manifest.json'}

  Définitif (signature gratuite par Mozilla, extension non publiée) :
    https://addons.mozilla.org/developers/ → « Soumettre un module » → « Par vous-même »
    → envoyez {archive}, puis ouvrez le fichier .xpi signé dans Firefox.

Vérifiez ensuite avec : athena browser status""")
    for archive, source in web.companion_archives():
        print(f"\nExtension d'appoint, à ajouter de la même façon :\n  essai : {source / 'manifest.json'}\n  à signer : {archive}")
    return 0


def cmd_word(args, cfg, commands) -> int:
    """Noms propres à reconnaître : `athena word add ANFR`, `athena word add Doctolib docteur libe`."""
    from . import vocabulary
    words = vocabulary.read()
    name = args.name
    if args.action == "list":
        for k, v in sorted(words.items()):
            print(f"  {k}" + (f"  (dit « {v} »)" if v else ""))
        if not words:
            print("  aucun nom. Exemple : athena word add ANFR")
        return 0
    if not name:
        print("usage : athena word add|remove <nom> [prononciation]")
        return 2
    if args.action == "remove":
        if words.pop(name, None) is None:
            print(f"« {name} » n'est pas dans la liste")
            return 1
        vocabulary.write(words)
        return 0
    how = " ".join(args.said).lower()
    words[name] = how
    vocabulary.write(words)
    print(f"ok : {name}   ({vocabulary.path()})")
    try:
        import vosk
        vosk.SetLogLevel(-1)
        for lang in cfg["languages"]:
            if model := models.guided_model(lang, cfg):
                m = vosk.Model(str(model))
                known = lambda w: m.vosk_model_find_word(w) >= 0
                ways = [how] if how and all(map(known, how.split())) else [] if how else vocabulary.pronounce(name, known)
                print(f"  [{lang}] " + (" / ".join(f"« {w} »" for w in ways) if ways else
                      f"le modèle ne connaît pas ces mots : écrivez la prononciation avec des mots courants, "
                      f"ex. athena word add {name} …"))
    except ImportError:
        pass
    return 0


def cmd_alias(args, cfg, commands) -> int:
    """Apprendre à Athena qu'un mot mal transcrit signifie un autre : `athena alias add mais mets`."""
    from . import config as C
    from .text import norm_word, tokenize

    mine = C.read_aliases()
    if args.action == "list":
        for k, v in sorted({**cfg.get("word_aliases", {}), **mine}.items()):
            print(f"  {k} -> {v}" + ("" if k in mine else "   (config.yaml)"))
        if not cfg.get("word_aliases") and not mine:
            print("  aucun alias. Exemple : athena alias add mais mets")
        return 0
    if args.action == "remove":
        if not args.heard or args.heard not in mine:
            print(f"pas d'alias « {args.heard} » dans {C.aliases_path()}")
            return 1
        del mine[args.heard]
        C.write_aliases(mine)
        print(f"retiré : {args.heard}")
        return 0
    if not (args.heard and args.meant):                       # add
        print("usage : athena alias add <mot entendu> <mot voulu>")
        return 2
    heard, meant = args.heard.lower(), args.meant.lower()
    if len(tokenize(heard)[0]) != 1 or len(tokenize(meant)[0]) != 1:
        print("un alias relie un mot à un mot (ex. : athena alias add mais mets)")
        return 2
    vocab = {w for lang in cfg["languages"] for c in commands for t in c.phrases.get(lang, []) for w in tokenize(t)[1]}
    mine[heard] = meant
    path = C.write_aliases(mine)
    print(f"ok : « {heard} » sera compris comme « {meant} »   ({path})")
    if norm_word(meant) not in vocab:
        print(f"  attention : « {meant} » n'apparaît dans aucune phrase du catalogue ; vérifiez l'orthographe.")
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
    p = sub.add_parser("config", help="interface : créer des commandes, activer les modules")
    p.add_argument("--port", type=int, default=8737)
    p.add_argument("--no-browser", action="store_true", help="affiche l'adresse sans ouvrir le navigateur")
    p.set_defaults(fn=cmd_ui)
    p = sub.add_parser("doctor", help="diagnostic : bureau détecté, outils de saisie, modèles")
    p.set_defaults(fn=cmd_doctor)
    p = sub.add_parser("context", help="afficher le contexte vu par Athena (fenêtres, active, onglets)")
    p.set_defaults(fn=cmd_context)
    p = sub.add_parser("alias", help="apprendre qu'un mot mal transcrit en signifie un autre (add / remove / list)")
    p.add_argument("action", choices=["add", "remove", "list"])
    p.add_argument("heard", nargs="?", help="le mot tel que transcrit (ex. : mais)")
    p.add_argument("meant", nargs="?", help="le mot voulu (ex. : mets)")
    p.set_defaults(fn=cmd_alias)
    p = sub.add_parser("browser", help="extension Firefox : cliquer dans les pages (install / status)")
    p.add_argument("action", choices=["install", "status"])
    p.set_defaults(fn=cmd_browser)
    p = sub.add_parser("word", help="noms propres à reconnaître (add / remove / list)")
    p.add_argument("action", choices=["add", "remove", "list"])
    p.add_argument("name", nargs="?")
    p.add_argument("said", nargs="*", help="comment il se prononce, en mots courants (facultatif)")
    p.set_defaults(fn=cmd_word)
    p = sub.add_parser("models", help="gérer les modèles vocaux")
    p.add_argument("action", choices=["download"])
    p.add_argument("langs", nargs="*", default=["fr", "en"], choices=["fr", "en"])
    p.add_argument("--large", action="store_true", help="le grand modèle (1 à 2 Go) : bien plus juste")
    p.set_defaults(fn=cmd_models)

    args = ap.parse_args(argv)
    if not args.cmd:
        args = ap.parse_args(["run"])
    return args.fn(args, load_config(), load_commands())


if __name__ == "__main__":
    raise SystemExit(main())
