"""Interface web locale (`athena config`) : créer des commandes, activer les modules.

Elle permet de définir des programmes à lancer : elle n'écoute que sur 127.0.0.1, exige un jeton tiré au
lancement (dans l'adresse affichée) et refuse tout autre nom d'hôte, pour qu'une page web ne puisse pas s'y glisser.
"""
from __future__ import annotations

import json
import secrets
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources

from . import commands, usercommands
from .config import BOOKS, load_config
from .engine import Engine

MAX_BODY = 200_000


def current(cfg: dict) -> dict:
    """cfg avec les contacts et le vocabulaire du moment."""
    fresh = load_config()   # applique aussi les mots mal entendus
    return {**cfg, **{key: fresh.get(key) or {} for key in [*BOOKS, "word_aliases"]}}


def state(cfg: dict) -> dict:
    settings = commands.read_settings()
    off = set(settings["disabled_commands"])
    mods = [{"id": m["id"], "title": m["title"], "description": m["description"], "missing": m["missing"],
             "enabled": m["id"] not in settings["disabled_modules"],
             "commands": [{"id": e["id"], "phrases": e.get("phrases") or {}, "enabled": e["id"] not in off,
                           "extra": settings["phrases"].get(e["id"], {}),
                           "confirm": bool(settings["confirm"].get(e["id"], e.get("confirm", False)))} for e in m["commands"]]}
            for m in commands.modules()]
    try:
        mine, problem = usercommands.read(), ""
    except usercommands.Invalid as e:
        mine, problem = [], str(e)
    return {"languages": cfg["languages"], "modules": mods, "problem": problem,
            "tables": usercommands.tables(current(cfg)),
            "user": [{**e, "enabled": e.get("id") not in off} for e in mine if isinstance(e, dict)]}


def try_phrase(cfg: dict, phrase: str) -> dict:
    """Quelle commande cette phrase déclencherait-elle ? Rien n'est exécuté."""
    engine = Engine(current(cfg), commands.load_commands(), dry_run=True)
    found = engine.best_match({lang: phrase for lang in cfg["languages"]})
    if not found:
        return {"found": False}
    return {"found": True, "id": found.command.id, "slots": found.slots, "score": found.score,
            "phrase": found.phrase}


def post(cfg: dict, path: str, body: dict) -> dict:
    if path == "/api/command":
        usercommands.save(body["command"], str(body.get("previous", "")))
    elif path == "/api/delete":
        usercommands.delete(str(body["id"]))
    elif path == "/api/toggle":
        usercommands.toggle(str(body["kind"]), str(body["id"]), bool(body["enabled"]))
    elif path == "/api/confirm":
        usercommands.set_confirm(str(body["id"]), bool(body["confirm"]))
    elif path == "/api/phrases":
        usercommands.set_phrases(str(body["id"]), body["phrases"])
    elif path == "/api/table":
        warning = usercommands.save_table(str(body["table"]), body["rows"])
        return {**state(cfg), "warning": warning}
    elif path == "/api/test":
        return try_phrase(cfg, str(body["phrase"]))
    else:
        raise KeyError(path)
    return state(cfg)


def make_server(cfg: dict, port: int, token: str) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, code: int, body: bytes, kind: str = "application/json") -> None:
            self.send_response(code)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; "
                             "style-src 'unsafe-inline'; connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data: dict) -> None:
            self._send(code, json.dumps(data).encode())

        def _local(self) -> bool:
            port = self.server.server_address[1]
            return self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}")

        def _allowed(self) -> bool:
            sent = self.headers.get("X-Athena-Token", "")
            return self._local() and secrets.compare_digest(sent.encode(), token.encode())

        def do_GET(self):
            if self.path == "/" and self._local():   # la page seule ne contient rien de vous
                page = resources.files("athena").joinpath("webui/index.html").read_bytes()
                return self._send(200, page, "text/html")
            if self.path == "/api/state" and self._allowed():
                return self._json(200, state(cfg))
            self._json(403, {"error": "accès refusé : ouvrez l'adresse affichée par `athena config`"})

        def do_POST(self):
            if not self._allowed():
                return self._json(403, {"error": "accès refusé : ouvrez l'adresse affichée par `athena config`"})
            try:
                size = int(self.headers.get("Content-Length", 0))
                if not 0 <= size <= MAX_BODY:
                    raise ValueError("requête trop grosse")
                self._json(200, post(cfg, self.path, json.loads(self.rfile.read(size))))
            except usercommands.Invalid as e:
                self._json(400, {"error": str(e)})
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                self._json(400, {"error": f"requête incorrecte : {e}"})
            except OSError as e:
                self._json(500, {"error": f"écriture impossible : {e}"})

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(cfg: dict, port: int = 8737, open_browser: bool = True) -> int:
    token = secrets.token_urlsafe(24)
    try:
        server = make_server(cfg, port, token)
    except OSError:   # port occupé : un autre, choisi par le système
        server = make_server(cfg, 0, token)
    url = f"http://127.0.0.1:{server.server_address[1]}/#{token}"
    print(f"Interface Athena : {url}\nCtrl+C pour quitter.", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print()
    finally:
        server.server_close()
    return 0
