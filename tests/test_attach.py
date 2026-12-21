"""Pièces jointes : le bon fichier, au bon endroit, sans rien envoyer."""
import base64

import pytest

from athena import attach, web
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
    ("joins le fichier rapport au mail", "konsole"), ("ajoute le fichier rapport en pièce jointe", "mail"),
    ("envoie un mail à maman avec le fichier rapport en pièce jointe", "konsole"),
    ("envoie le fichier rapport par mail à maman", "youtube"), ("envoie le fichier rapport à maman", "youtube"),
])
def test_into_the_draft(home, text, scene, monkeypatch, capsys):
    out = say(text, scene, monkeypatch, capsys)
    assert "pièce jointe au brouillon" in out and "rapport.pdf" in out and "Envoyer" not in out
    assert "body=" not in out


@pytest.mark.parametrize("text,scene", [
    ("envoie le fichier rapport à thibaut", "youtube"), ("joins le fichier rapport", "discord"),
])
def test_into_the_conversation(home, text, scene, monkeypatch, capsys):
    out = say(text, scene, monkeypatch, capsys)
    assert "copie du fichier" in out and "ctrl+v" in out and "'Return'" not in out.split("copie du fichier")[1]


def test_nowhere_to_put_it(home, monkeypatch, capsys):
    assert "Ouvrez d'abord" in say("joins le fichier rapport", "konsole", monkeypatch, capsys)


def test_the_file_travels_in_pieces(tmp_path, monkeypatch):
    path = tmp_path / "gros.bin"
    path.write_bytes(bytes(range(256)) * 4000)
    pieces = []
    monkeypatch.setattr(web, "request", lambda m: ("sock", {"ok": True}))
    monkeypatch.setattr(web, "_call", lambda host, m: pieces.append(m) or {"ok": True})
    assert attach.to_mail(path) == "ok" and len(pieces) == 3
    assert [p["first"] for p in pieces] == [True, False, False] and pieces[-1]["last"]
    assert b"".join(base64.b64decode(p["data"]) for p in pieces) == path.read_bytes()
    assert max(len(p["data"]) for p in pieces) < 1_000_000
