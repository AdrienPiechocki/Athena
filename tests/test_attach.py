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


@pytest.mark.parametrize("text,scene", [
    ("envoie le fichier rapport à thibaut", "youtube"), ("joins le fichier rapport", "discord"),
])
def test_into_the_conversation(home, text, scene, monkeypatch, capsys):
    monkeypatch.setattr(fakedesk, "fake_available", lambda: True)   # un bureau qui trouve la fenêtre de Discord
    monkeypatch.setattr(fakedesk, "fake_windows", lambda: [{"wid": 1, "app_id": "discord", "title": "Discord"}])
    out = say(text, scene, monkeypatch, capsys)
    assert "copie du fichier" in out and "ctrl+v" in out and "'Return'" not in out.split("copie du fichier")[1]


def test_nowhere_to_put_it(home, monkeypatch, capsys):
    assert "Ouvrez d'abord" in say("joins le fichier rapport", "konsole", monkeypatch, capsys)
