"""« le fichier sélectionné » : celui de l'explorateur, puis « envoie-le à X »."""
import subprocess

import pytest

from athena import attach, context, memory, windows
from athena.commands import load_commands
from athena.config import DEFAULTS
from athena.engine import Engine


@pytest.fixture
def scene(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    file = tmp_path / "rapport final.pdf"
    file.write_text("x")
    dolphin = {"wid": 1, "app_id": "org.kde.dolphin", "title": "Documents"}
    monkeypatch.setattr(context, "gather", lambda *a: context.Context(windows=[dolphin], active=dolphin))
    monkeypatch.setattr(attach, "clipboard_files", lambda: [file])
    monkeypatch.setattr(attach, "_held", float("-inf"))
    monkeypatch.setattr(windows, "window_action_wid", lambda *a: None)
    return file


def test_copy_selected(scene, capsys):
    Engine(dict(DEFAULTS), load_commands(), dry_run=True).run_command({"fr": "copie le fichier sélectionné"})
    out = capsys.readouterr().out
    assert "[dry-run]" in out and "J'ai copié rapport final.pdf" in out and "Vers quel dossier" not in out
    assert memory.last() == scene
    assert attach.pronoun("je veux que tu l envoies à antonin sur discord") == "joins cela à antonin sur discord"


def test_pronoun_needs_a_copied_file(scene):
    assert attach.pronoun("envoie le à antonin") == "envoie le à antonin"
    assert attach.pronoun("envoie le message à antonin") == "envoie le message à antonin"


@pytest.mark.parametrize("said", ["copie ce fichier", "copie le fichier"])
def test_this_file_in_the_file_manager(scene, said, capsys):
    Engine(dict(DEFAULTS), load_commands(), dry_run=True).run_command({"fr": said})
    out = capsys.readouterr().out
    assert "J'ai copié rapport final.pdf" in out and "Vers quel dossier" not in out


def test_this_file_elsewhere_is_left_alone():
    assert attach.pointed("copie ce fichier", context.Context()) == "copie ce fichier"
    dolphin = context.Context(active={"app_id": "org.kde.dolphin"})
    assert attach.pointed("ouvre ce fichier", dolphin) == "ouvre ce fichier"


@pytest.mark.parametrize("said", [
    "copie le fichier sélectionné est envoyé sur discord à antonin",   # phrase réellement entendue
    "copie le fichier sélectionné et envoie-le à antonin sur discord",
    "copie le fichier sélectionné et en voleur antonin sur discord",    # phrase réellement entendue
])
def test_copy_then_send(said):
    assert attach.pronoun(said) == "copie le fichier sélectionné puis joins cela à antonin sur discord"


def test_flatpak_gets_the_file_through_the_portal(tmp_path, monkeypatch):
    def run(argv, **kw):
        out = "dev.vencord.Vesktop\n" if argv[1] == "ps" else "/run/user/1000/doc/abc/notes.md\n"
        return subprocess.CompletedProcess(argv, 0, out, "")

    monkeypatch.setattr(attach.shutil, "which", lambda _: "/usr/bin/flatpak")
    monkeypatch.setattr(attach.subprocess, "run", run)
    assert str(attach.readable_by(tmp_path / "notes.md", ["vesktop"])) == "/run/user/1000/doc/abc/notes.md"
    assert attach.readable_by(tmp_path / "notes.md", ["legcord"]) == tmp_path / "notes.md"


def test_the_copied_file_stays_the_one_copied(scene, monkeypatch, capsys):
    engine = Engine(dict(DEFAULTS), load_commands(), dry_run=True)
    engine.run_command({"fr": "copie ce fichier"})
    capsys.readouterr()
    monkeypatch.setattr(attach, "selected", lambda *a: pytest.fail("la sélection ne doit pas être relue"))
    engine.run_command({"fr": "joins le fichier copié"})
    assert memory.last() == scene
