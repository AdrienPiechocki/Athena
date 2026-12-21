"""Cliquer dans une application de bureau (phrases réellement entendues devant Ludodex)."""
import json
import subprocess
from pathlib import Path

import pytest

from athena import appui, executor, web, windows
from athena.commands import load_commands
from athena.config import DEFAULTS
from athena.context import Context
from athena.correction import Request, correct
from athena.retrieval import Retriever

REGISTRY = {c.id: c for c in load_commands()}
BUTTONS = [{"i": 0, "label": "Bibliothèque"}, {"i": 1, "label": "Succès"}, {"i": 2, "label": "Fermer"}]


def run(text, app, buttons, monkeypatch):
    calls = []

    def helper(command, title, name, *rest, **kw):
        calls.append((command, *rest))
        return json.dumps(buttons) if command == "list" else "ok"

    monkeypatch.setattr(appui, "_helper", helper)
    monkeypatch.setattr(web, "request", lambda m: (None, None))
    window = {"wid": "1", "app_id": f"io.github.x.{app}", "title": app}
    env = Context(windows=[window], active=window, commands=REGISTRY)
    said = executor.execute(Retriever(list(REGISTRY.values()), "fr").search(text)[0], DEFAULTS, False, env)
    return said, [c for c in calls if c[0] == "click"]


@pytest.mark.parametrize("text", ["va dans l'onglet succès", "clique sur le bouton succès",
                                  "va sur le bouton succès de l'ue de dax"])
def test_click_in_the_active_app(monkeypatch, text):
    assert run(text, "Ludodex", BUTTONS, monkeypatch) == ("Voilà", [("click", "1", "Succès")])


def test_unreadable_app_says_so(monkeypatch):
    said, clicks = run("clique sur le bouton succès", "Ludodex", [], monkeypatch)
    assert "rouvrez" in said and not clicks


def test_terminal_leaves_the_page_in_charge(monkeypatch):
    said, clicks = run("clique sur le bouton succès", "konsole", [], monkeypatch)
    assert "boutons" not in said and not clicks


def test_correction_with_du():                 # phrase réellement entendue
    previous = Request("clique sur le bouton site", "clique", "bouton site")
    assert correct("je parlais du bouton filtre", previous) == "clique sur le bouton filtre"


def test_closing_asks_first(monkeypatch):
    said, clicks = run("clique sur fermer", "Ludodex", [{"i": 0, "label": "Supprimer"}], monkeypatch)
    assert not clicks


def test_second_listen_uses_the_app_buttons(monkeypatch):      # entendu en vrai : « open source » devenu « obtenir sur »
    from athena import context
    from athena.engine import Engine
    window = {"wid": "1", "app_id": "io.github.x.Ludodex", "title": "Ludodex"}
    monkeypatch.setattr(context, "gather", lambda *a, **k: Context(windows=[window], active=window, commands=REGISTRY))
    monkeypatch.setattr(appui, "items", lambda *a: [{"i": 0, "label": "Ouvrir Steam"}])
    monkeypatch.setattr(web, "labels", lambda: ["Obtenir"])       # la page Firefox derrière : hors sujet
    engine = Engine(DEFAULTS, list(REGISTRY.values()), dry_run=True)
    assert "Obtenir" not in engine.known_names() and "Ouvrir Steam" in engine.known_names()

    class Ear:
        def known(self, lang, word):
            return True

        def decode(self, lang, phrases):
            assert "athena clique sur le bouton ouvrir steam" in phrases
            return "athena clique sur le bouton ouvrir steam", 1.0

    heard = engine.refine({"fr": "athéna clique sur le bouton open source"}, Ear())
    assert heard == {"fr": "athena clique sur le bouton Ouvrir Steam"} or "steam" in heard["fr"].lower()


@pytest.mark.parametrize("text,label", [("appuie sur le bouton démo", "Démos"),       # phrases réellement entendues
                                        ("appuie sur le bouton pokémon", "Pokemon")])
def test_collection_row_goes_through_the_keyboard(monkeypatch, text, label):
    monkeypatch.setattr(appui, "_keys", lambda: ["key"])
    rows = [{"i": 0, "label": "Démos", "row": True}, {"i": 1, "label": "Pokemon", "row": True}]
    calls = []

    def helper(command, title, name, *rest, **kw):
        calls.append((command, *rest))
        return json.dumps(rows) if command == "list" else "ok"

    monkeypatch.setattr(appui, "_helper", helper)
    window = {"wid": "1", "app_id": "io.github.x.Ludodex", "title": "Ludodex"}
    env = Context(windows=[window], active=window, commands=REGISTRY)
    executor.execute(Retriever(list(REGISTRY.values()), "fr").search(text)[0], DEFAULTS, False, env)
    assert calls[-1] == ("press", str(int(label == "Pokemon")), label, "key")


def test_key_command_output_does_not_mix_with_the_answer():
    """Le « ok » de la commande des touches se mêlait à la réponse : « je ne trouve pas » après un parcours réussi."""
    if not Path("/usr/bin/python3").exists():
        pytest.skip("pas de Python système")
    code = ("import sys,types; g=types.ModuleType('gi'); g.require_version=lambda *a: None; r=types.ModuleType('gi.repository'); "
            "r.Atspi=None; sys.modules.update({'gi': g, 'gi.repository': r}); sys.path.insert(0, sys.argv[1]); "
            "import appui_helper as h; print(h.send(['echo','bavard'],'Return'), h.send(['false'],'Tab'))")
    out = subprocess.run(["/usr/bin/python3", "-c", code, str(appui.HELPER.parent)], capture_output=True, text=True)
    assert out.stdout == "True False\n"


@pytest.mark.parametrize("text", ["fait clic droit sur le bouton steam", "clic droit sur steam"])  # entendu en vrai
@pytest.mark.parametrize("supported", [True, False])
def test_right_click_in_an_app(monkeypatch, text, supported):
    clicks = []
    monkeypatch.setattr(windows, "click", lambda *a: clicks.append(a) or supported)
    said, lefts = run(text, "Ludodex", [{"i": 0, "label": "Steam", "row": True, "at": [100, 345]}], monkeypatch)
    assert clicks == [("1", 100, 345)] and not lefts and (said == "Voilà") == supported


@pytest.mark.parametrize("supported", [True, False])
def test_right_click_on_a_page(monkeypatch, supported):
    asked, keys, clicks = [], [], []

    def call(host, message):
        asked.append(message["action"])
        return {"ok": True, "x": 40.4, "y": 90}

    monkeypatch.setattr(web, "_call", call)
    monkeypatch.setattr(web, "items", lambda: [{"i": 0, "kind": "", "label": "radio-dev", "host": "p"}])
    monkeypatch.setattr(windows, "click", lambda *a: clicks.append(a) or supported)
    monkeypatch.setattr(windows, "keys", lambda combo, *a: keys.append(combo))
    monkeypatch.setattr(windows, "window_action_wid", lambda *a: None)
    web.run("page_click", "radio dev", "fr", False, DEFAULTS, right={"wid": "7"})
    assert clicks == [("7", 40.4, 90)]
    assert (asked, keys) == ((["pick", "point"], []) if supported else (["pick", "point", "focus"], ["shift+F10"]))


def test_right_click_without_a_name(monkeypatch):
    keys = []
    monkeypatch.setattr(windows, "keys", lambda combo, *a: keys.append(combo))
    executor.execute(Retriever(list(REGISTRY.values()), "fr").search("fais un clic droit")[0], DEFAULTS, False, Context())
    assert keys == ["shift+F10"]
