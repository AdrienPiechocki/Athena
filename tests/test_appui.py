"""Cliquer dans une application de bureau (phrases réellement entendues devant Ludodex)."""
import json

import pytest

from athena import appui, executor, web
from athena.commands import load_commands
from athena.config import DEFAULTS
from athena.context import Context
from athena.correction import Request, correct
from athena.retrieval import Retriever

REGISTRY = {c.id: c for c in load_commands()}
BUTTONS = [{"i": 0, "label": "Bibliothèque"}, {"i": 1, "label": "Succès"}, {"i": 2, "label": "Fermer"}]


def run(text, app, buttons, monkeypatch):
    calls = []

    def helper(command, title, name, *rest):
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
