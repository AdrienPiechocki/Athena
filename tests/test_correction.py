"""Corriger la demande précédente (phrases réellement entendues)."""
import pytest

from athena import correction, memory
from athena.correction import Request
from athena.engine import Engine
from athena.commands import load_commands
from athena.config import DEFAULTS
from test_fileops import engine, home, opened, say  # noqa: F401  (mêmes outils)


@pytest.mark.parametrize("previous,heard,expected", [
    (Request("ouvre le dossier cyber realm dans le dossier vidéo", "ouvre", "cyber realm dans le dossier vidéo"),
     "je voulais dire la vidéo cyber rime pas le dossier", "ouvre la vidéo cyber rime"),
    (Request("lance la vidéo de sibérie hlm", "lance", "vidéo de sibérie hlm"),
     "je parlais de cyber realm", "lance la vidéo de cyber realm"),
    (Request("ouvre le dossier cyber realm", "ouvre", "cyber realm"), "non la vidéo pas le dossier",
     "ouvre la vidéo cyber realm"),
    (Request("va sur twitch", "va", "twitch"), "non je voulais dire youtube", "va sur youtube"),
])
def test_correct(previous, heard, expected):
    assert correction.correct(heard, previous) == expected


def test_nothing_to_correct():
    assert correction.correct("je voulais dire bonjour", None) is None
    assert correction.correct("monte le volume", Request("ouvre x", "ouvre", "x")) is None
    assert not correction.is_correction("non merci") and correction.is_correction("non merci", woke=True)


def test_the_real_conversation(home, engine, opened, monkeypatch):  # noqa: F811
    monkeypatch.setattr("athena.executor.resolve_app", lambda *a, **k: None)
    (home / ".config/user-dirs.dirs").write_text('XDG_VIDEOS_DIR="$HOME/Vidéos"\n')
    (home / "Vidéos").mkdir()
    for n in ("CyberRealm.mp4", "CyberRealm.fr.srt"):
        (home / "Vidéos" / n).write_text("x")
    video = str(home / "Vidéos/CyberRealm.mp4")
    say(engine, "athena ouvre le dossier cyber realm dans le dossier vidéo")
    assert opened == [video]
    say(engine, "je voulais dire la vidéo cyber rime pas le dossier athena")
    assert say(engine, "je parlais de cyber realm") == "executed"      # sans « Athena »
    assert opened == [video] * 3
    assert say(engine, "non merci") == "ignored"


def test_open_folder_and_video(home, engine, opened, monkeypatch):  # noqa: F811  (phrase réellement entendue)
    monkeypatch.setattr("athena.executor.resolve_app", lambda *a, **k: None)
    monkeypatch.setattr("athena.context.wait_browser", lambda *a, **k: None)
    (home / ".config/user-dirs.dirs").write_text('XDG_VIDEOS_DIR="$HOME/Vidéos"\n')
    (home / "Vidéos").mkdir()
    (home / "Vidéos/CyberRealm.mp4").write_text("x")
    say(engine, "athena ouvre le dossier vidéo et la vidéo cyber realm")
    assert opened == [str(home / "Vidéos"), str(home / "Vidéos/CyberRealm.mp4")]


def test_a_name_with_and_stays_whole(engine):  # noqa: F811
    assert engine.plan_compound({"fr": "ouvre le dossier tom et jerry"}) is None


def test_two_opens_with_a_misheard_name(home, engine, opened, monkeypatch):  # noqa: F811  (phrase réellement entendue)
    monkeypatch.setattr("athena.executor.resolve_app", lambda *a, **k: None)
    (home / ".config/user-dirs.dirs").write_text('XDG_VIDEOS_DIR="$HOME/Vidéos"\n')
    (home / "Vidéos").mkdir()
    (home / "Vidéos/CyberRealm.mp4").write_text("x")
    say(engine, "athena ouvre le dossier vidéo et ouvre la vidéo de sébum realm")
    assert opened == [str(home / "Vidéos"), str(home / "Vidéos/CyberRealm.mp4")]


def test_again(engine, capsys):  # noqa: F811  (« remonte un peu la page », puis « encore Athena »)
    say(engine, "remonte un peu la page athena")
    capsys.readouterr()
    for heard in ("encore athena", "encore une fois"):
        say(engine, heard)
        assert "-> page.up" in capsys.readouterr().out
    assert say(engine, "encore un café") == "ignored"


@pytest.mark.parametrize("previous,heard,expected", [
    (Request("va l onglet flash af cho", "va", "flash af cho"),       # phrase réellement entendue
     "je parlais de l'onglet flash info", "va l onglet flash info"),
    (Request("va d anglais flash info", "va", "d anglais flash info"),
     "je parlais de l'onglet flash info", "va sur l'onglet flash info"),
])
def test_correct_a_tab(previous, heard, expected):
    assert correction.correct(heard, previous) == expected


def test_correcting_one_command_of_a_compound(capsys):   # phrase réellement entendue
    engine = Engine(dict(DEFAULTS), load_commands(), dry_run=True)
    engine.on_utterance({"fr": "athena mets pause sur la musique et remets le son de l'onglet stream"})
    assert engine.previous.text == "remets le son de l'onglet stream"
    assert correction.correct("je parlais de l'onglet twitch", engine.previous) == "remets le son de l'onglet twitch"


def test_stream_back_with_sound():   # phrase réellement entendue
    engine = Engine(dict(DEFAULTS), load_commands(), dry_run=True)
    for text in ("remet le stream en son", "remets le stream en son"):
        match = engine.best_match({"fr": text})
        assert match and match.command.id == "stream.unmute", (text, match)


def test_and_put_heard_as_aimer():   # phrase réellement entendue
    from athena.engine import normalize
    engine = Engine(dict(DEFAULTS), load_commands(), dry_run=True)
    text = normalize("remet le son du stream aimer la musique en pause")
    plan = engine.plan_compound({"fr": text})
    assert plan and [m.command.id for m in plan] == ["stream.unmute", "media.pause"], (text, plan)
    assert normalize("je voudrais aimer la vie") == "je voudrais aimer la vie"


def test_mute_heard_as_mieux_que():   # phrase réellement entendue
    from athena.engine import normalize
    engine = Engine(dict(DEFAULTS), load_commands(), dry_run=True)
    for said, source in (("mieux que le stream", "stream"), ("mute le stream", "stream"), ("mi-août le stream", "stream"), ("mute twitch", "twitch")):
        match = engine.best_match({"fr": normalize(said)})
        assert match and (match.command.id, match.slots) == ("stream.mute", {"source": source}), (said, match)
    assert normalize("c'est mieux que le stream d'hier") == "c'est mieux que le stream d'hier"


def test_correction_stays_on_bookmarks():
    previous = correction.Request("ouvre le marque page qui tombe", "ouvre", "qui tombe")
    assert correction.correct("je parle de guitare", previous) == "ouvre le marque page guitare"


class Ear:
    """Réécoute guidée : ce que Vosk a rendu sur la vraie phrase."""

    def __init__(self, heard, confidence=1.0):
        self.heard, self.confidence = heard, confidence

    def decode(self, lang, phrases):
        return self.heard, self.confidence

    def known(self, lang, word):
        return True


@pytest.mark.parametrize("heard", ["athéna mélodieux en pose et ouvre github",
                                   "athéna mélodieux impose et ouvre github",
                                   "athéna mail audio en pause et ouvre github"])
def test_garbled_first_command_is_reheard(heard):
    engine = Engine(DEFAULTS, load_commands(), dry_run=True)
    fixed = engine.refine({"fr": heard}, Ear("athena mets l'audio en pause ouvre quitte"))
    assert fixed == {"fr": "athena mets l'audio en pause et ouvre github"}


def test_and_swallowed_with_the_name():
    """« et va sur » entendu « eva sur » : la réécoute connaît le nom."""
    engine = Engine(DEFAULTS, load_commands(), dry_run=True)
    engine.known_names = lambda page=True: {"GitHub": ""}
    fixed = engine.refine({"fr": "athéna mélodieux on pose eva sur github"},
                          Ear("athena mets l'audio en pause va sur github"))
    assert fixed == {"fr": "athena mets l'audio en pause et va sur github"}
    assert engine.refine({"fr": "athéna mélodieux on pose eva sur github"},
                         Ear("athena mets l'audio en pause va sur discord")) != fixed


@pytest.mark.parametrize("heard,reheard,confidence", [
    ("athéna bonjour tout le monde et ouvre github", "athena mets l'audio en pause ouvre quitte", 1.0),
    ("athéna mélodieux en pose et ouvre github", "athena mets l'audio en pause ouvre quitte", 0.6),
    ("athéna la fenêtre et ouvre github", "athena ferme la fenêtre ouvre quitte", 1.0),
])
def test_reheard_head_is_refused(heard, reheard, confidence):
    engine = Engine(DEFAULTS, load_commands(), dry_run=True)
    assert engine._hear_head({"fr": heard}, {"fr": heard}, Ear(reheard, confidence), (), False) is None


def test_pause_then_bookmark():
    said = "mets l'audio en pause et ouvre le marque-page github"
    plan = Engine(DEFAULTS, load_commands(), dry_run=True).plan_compound({"fr": said})
    assert [(m.command.id, m.slots) for m in plan] == [("media.pause", {}), ("bookmarks.open", {"name": "github"})]
