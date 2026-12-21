"""Choisir un mot, une phrase ou un paragraphe."""
import pytest

from athena import textpick
from test_situation import ids

TEXT = ["Menu",
        "La liberté est un droit. Elle se défend chaque jour, sans relâche, partout dans le monde.",
        "En résumé, le budget est voté ! Le reste attendra la rentrée prochaine, comme prévu au départ."]
BLOCKS = [{"text": t, "caret": None, "seen": True} for t in TEXT]


def chosen(unit, said="", blocks=BLOCKS):
    found = textpick.pick(blocks, unit, said)
    return found and blocks[found[0]]["text"][found[1]:found[2]]


@pytest.mark.parametrize("unit,said,expected", [
    ("word", "liberté", "liberté"), ("word", "zèbre", None),
    ("sentence", "qui contient budget", "En résumé, le budget est voté !"),
    ("sentence", "qui commence par le reste", "Le reste attendra la rentrée prochaine, comme prévu au départ."),
    ("paragraph", "premier", TEXT[1]), ("paragraph", "dernier", TEXT[2]), ("paragraph", "qui parle de budget", TEXT[2]),
    ("paragraph", "", TEXT[1]), ("paragraph", "neuvième", None), ("word", "", None),
])
def test_pick(unit, said, expected):
    assert chosen(unit, said) == expected


def test_at_the_cursor_and_lines():
    blocks = [{"text": "un deux\ntrois quatre. cinq", "caret": 10, "seen": True}]
    assert [chosen(u, blocks=blocks) for u in ("word", "sentence", "paragraph")] == \
        ["trois", "trois quatre.", "trois quatre. cinq"]


@pytest.mark.parametrize("text,cmd", [
    ("sélectionne le mot liberté", "select.word_which"), ("sélectionne la phrase", "select.sentence"),
    ("sélectionne le deuxième paragraphe", "select.paragraph_which"), ("sélectionne tout", "selection.all"),
])
def test_phrases(text, cmd):
    assert ids("youtube", text) == [cmd]
