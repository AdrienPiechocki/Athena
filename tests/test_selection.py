"""La sélection : copiée, lue, ou mise à la place de « la sélection » dans la demande."""
import pytest

from athena import selection
from athena.config import DEFAULTS
from athena.engine import Engine
from athena.executor import execute
from test_situation import CMDS, env, ids


@pytest.mark.parametrize("text,cmd", [
    ("copie", "selection.copy"), ("copie ça", "selection.copy"), ("copie la sélection", "selection.copy"),
    ("colle", "selection.paste"), ("lis la sélection", "selection.read"), ("sélectionne tout", "selection.all"),
    ("coupe la sélection", "selection.cut"), ("supprime le fichier sélection", "fs.trash"),
])
def test_phrases(text, cmd):
    assert ids("youtube", text) == [cmd]


def run(text, scene="konsole", cfg=None):
    e = Engine(dict(DEFAULTS, **(cfg or {})), CMDS, dry_run=True)
    return execute(e.best_match({"fr": text}), e.cfg, True, env(scene))


def test_copy_and_read(monkeypatch, capsys):
    monkeypatch.setattr(selection, "get", lambda: "bonjour le monde")
    assert run("copie ça") == "Copié" and "16 caractères" in capsys.readouterr().out
    assert run("lis la sélection") == "bonjour le monde"


@pytest.mark.parametrize("text,shown", [
    ("cherche la sélection", "les+lions"), ("cherche ça sur wikipédia", "les+lions"), ("tape la sélection", "les lions"),
])
def test_the_selection_stands_for_its_text(text, shown, monkeypatch, capsys):
    monkeypatch.setattr(selection, "get", lambda: "les\nlions")
    run(text)
    out = capsys.readouterr().out
    assert shown in out or shown.replace("+", "%20") in out


@pytest.mark.parametrize("text", ["copie", "cherche la sélection", "tape la sélection"])
def test_nothing_selected(text):
    assert run(text) == "Rien n'est sélectionné"


@pytest.mark.parametrize("text,cmd", [
    ("envoie un mail à maman objet test message la sélection", "mail.write"),
    ("écris à thibaut la sélection", "discord.write"), ("mets la sélection en objet", "mail.subject"),
])
def test_sending_the_selection(text, cmd):
    assert ids("youtube", text) == [cmd]
