"""Pièces jointes : le bon fichier, au bon endroit, sans rien envoyer."""

import pytest

import fakedesk

from athena import web
from athena.config import DEFAULTS
from athena.engine import Engine
from test_situation import CMDS, env

CFG = {"contacts": {"thibaut": "kh"}, "emails": {"maman": "m@example.org"}}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    (tmp_path / "Documents").mkdir()
    (tmp_path / "Documents/rapport.pdf").write_text("x")
    return tmp_path


def say(text, scene, monkeypatch, capsys):
    from athena import context
    monkeypatch.setattr(context, "gather", lambda *a: env(scene))
    Engine(dict(DEFAULTS, **CFG), CMDS, dry_run=True).run_command({"fr": text})
    return capsys.readouterr().out
