"""La sélection : copiée, lue, ou mise à la place de « la sélection » dans la demande."""
import pytest

from athena import selection
from athena.config import DEFAULTS
from athena.engine import Engine
from athena.executor import execute
from test_situation import CMDS, env, ids
import fakedesk as fd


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
    ("cherche la sélection", "les+lions"),
    ("cherche ça sur wikipédia", "les+lions"),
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
    ("écris à thibaut la sélection", "discord.write"),
])
def test_sending_the_selection(text, cmd):
    assert ids("youtube", text) == [cmd]


@pytest.mark.parametrize("said,same", [
    ("envoie le message à thibault", True),
    ("envoie ça à zorglub", True),
])
def test_only_known_people_and_clear_requests(said, same):
    e = Engine(dict(DEFAULTS, contacts={"thibault": "kh"}, emails={"maman": "m@example.org"}), CMDS, dry_run=True)
    assert (e._forward(said) == said) is same


def test_typographic_apostrophe_is_typed_anyway(monkeypatch):
    from athena import windows
    typed = []

    def inject(kind, text, dry):
        if "’" in text:
            raise windows.WindowError("no_input", "caractère non tapable")
        typed.append(text)
        return True

    monkeypatch.setattr(fd, "fake_available", lambda: True)
    monkeypatch.setattr(fd, "fake_input", inject)
    windows.type_text("l’heure « juste »", dict(DEFAULTS))
    assert typed == ["l'heure \" juste \""]


@pytest.mark.parametrize("said,refers", [("copie ça", False), ("copie ça dans documents", True), ("copie-le", True)])
def test_copy_this_is_the_selection_not_a_file(said, refers):
    from athena import memory
    assert (memory.refer(said) != said) is refers


def test_copying_a_file_is_not_a_send():
    e = Engine(dict(DEFAULTS, contacts={"thibault": "kh"}), CMDS, dry_run=True)
    for said in ("copie ça dans documents", "copie la sélection et ouvre discord", "copie le rapport et en thibault"):
        assert e._forward(said) == said


@pytest.mark.parametrize("said", ["retire le message", "enlève le message"])
def test_remove_the_draft(said):
    assert ids("discord", said) == ["discord.clear"]


def test_telling_that_you_copied_stays_a_message():
    assert not selection.COPIED.search("je viens de copier tes photos sur la clé")
    assert not selection.COPIED.search("thibault j'ai copié le dossier")
