"""Langue qui fourche : réécoute parmi les phrases du catalogue, puis « Tu voulais dire … ? » (réécoute simulée)."""
import pytest

from athena import context, rescue
from athena.commands import load_commands
from athena.config import DEFAULTS
from athena.engine import Engine
from athena.text import parse_duration, parse_number, tokenize

FREE = {"fr": "athéna mélodieux à une minute vingt"}


class Ear:
    def __init__(self, heard, confidence=0.95):
        self.heard, self.confidence, self.phrases = heard, confidence, []

    def known(self, lang, word):
        return True

    def decode(self, lang, phrases):
        self.phrases = phrases
        return self.heard, self.confidence


@pytest.fixture
def engine(monkeypatch):
    e = Engine(dict(DEFAULTS), load_commands(), dry_run=True)
    monkeypatch.setattr(e, "known_names", lambda *a: {})
    monkeypatch.setattr("athena.context.gather", lambda *a: context.Context(commands=e.registry))
    return e


def say(engine, texts, ear):
    return engine.on_utterance(engine.refine(texts, ear))


@pytest.mark.parametrize("heard", ["athena mets l'audio à une minute vingt", "athena mets l'audio à minute vingt"])
def test_guess_asks_then_runs(engine, capsys, heard):
    assert say(engine, FREE, Ear(heard)) == "confirm"
    out = capsys.readouterr().out
    assert "Tu voulais dire « mets l'audio à " in out and "-> media.video_to" not in out
    assert engine.on_utterance({"fr": "oui"}) == "executed"
    assert "-> media.video_to" in capsys.readouterr().out


def test_no_cancels(engine):
    say(engine, FREE, Ear("athena monte le volume"))
    assert engine.on_utterance({"fr": "non"}) == "cancelled" and not engine.guess


def test_another_request_drops_the_question(engine, capsys):
    say(engine, FREE, Ear("athena monte le volume"))
    assert engine.on_utterance({"fr": "athena coupe le son"}) == "executed"
    assert "-> volume.mute" in capsys.readouterr().out and not engine.guess


def test_late_yes_does_nothing(engine):
    say(engine, FREE, Ear("athena monte le volume"))
    engine.guess = (*engine.guess[:2], 0)
    assert engine.on_utterance({"fr": "oui"}) == "ignored"


@pytest.mark.parametrize("heard,confidence", [
    ("athena monte le volume", 0.5),                # pas sûr
    ("athena [unk] le volume", 0.99),
    ("monte le volume", 0.99),                      # le mot d'éveil a disparu
    ("athena ferme l'onglet reporte quoi", 0.99),   # mots de la grammaire recombinés
])
def test_doubtful_guess_is_dropped(engine, heard, confidence):
    assert say(engine, FREE, Ear(heard, confidence)) == "unknown"


def test_nothing_reheard_when_understood(engine):
    ear = Ear("athena coupe le son")
    assert say(engine, {"fr": "athena monte le volume"}, ear) == "executed" and not ear.phrases


def test_nothing_reheard_without_wake_word(engine):
    ear = Ear("athena coupe le son")
    assert say(engine, {"fr": "mélodieux à une minute vingt"}, ear) == "ignored" and not ear.phrases


def test_sensitive_commands_are_never_offered(engine):
    phrases = engine.retrievers["fr"].phrases
    sensitive = {p.template for p in phrases if p.command.confirm and not p.slots}
    assert sensitive and not sensitive & set(rescue.grammar(phrases, "fr", "athena"))


@pytest.mark.parametrize("lang", ["fr", "en"])
def test_numbers_read_back(lang):
    for n in range(101):
        assert parse_number(tokenize(rescue.number(n, lang))[1]) == n
    assert parse_duration(["minute", "vingt"]) == 80


def test_wake_word_heard_at_the_end(engine):   # phrase réellement entendue : « audio suivant athena »
    assert say(engine, {"fr": "odieux suivant athéna"}, Ear("audio suivant athena")) == "confirm"
    assert engine.guess[1] == "audio suivant"
