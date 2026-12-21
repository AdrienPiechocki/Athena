"""Brouillons de mails : préparés, jamais envoyés sans confirmation."""
from urllib.parse import unquote

import pytest

from athena import mail, web
from athena.commands import load_commands
from athena.config import DEFAULTS
from athena.engine import Engine
from athena.executor import execute
from test_situation import env, ids

CMDS = load_commands()
BOOK = {"thibaut": "t@example.org", "martin": "m@example.org"}


@pytest.mark.parametrize("said,expected", [
    ("thibaut objet réunion message on se voit demain", ("t@example.org", "Réunion", "On se voit demain")),
    ("thibaut avec pour objet les vacances", ("t@example.org", "Les vacances", "")),
    ("bonne année à thibaut", ("t@example.org", "", "Bonne année")),
    ("thibaut qui dit j arrive", ("t@example.org", "", "J'arrive")),
    ("thibaut j ai bien reçu ton message merci", ("t@example.org", "", "J'ai bien reçu ton message merci")),
    ("thibaut", ("t@example.org", "", "")),
    ("zorglub objet bonjour", ("", "Bonjour", "")),
])
def test_parse(said, expected):
    got = mail.parse(said, BOOK)
    assert got == expected if expected[0] else not got[0]


def test_draft_address_is_what_proton_reads():
    url = mail.draft_url("t@example.org", "Ça & là", "à demain ?")
    head, handoff = url.split("#mailto=")
    assert head == "https://mail.proton.me/u/0/inbox/"
    assert unquote(handoff) == "mailto:t@example.org?subject=%C3%87a%20%26%20l%C3%A0&body=%C3%A0%20demain%20%3F"


@pytest.mark.parametrize("text,cmd", [
    ("envoie un mail à thibaut objet test", "mail.write"), ("écris un mail de bonne année à thibaut", "mail.write"),
    ("envoie le mail", "mail.send"), ("envoie le message", "discord.send"), ("ouvre le mail de thibaut", "page.mail"),
    ("écris à thibaut salut", "discord.write"),
])
def test_phrases(text, cmd):
    assert ids("konsole", text) == [cmd]


def test_writing_opens_a_draft_and_sends_nothing(capsys):
    e = Engine(dict(DEFAULTS, emails=BOOK), CMDS, dry_run=True)
    said = execute(e.best_match({"fr": "envoie un mail à thibaut objet essai"}), e.cfg, True, env("konsole"))
    out = capsys.readouterr().out
    assert "t@example.org" in said and "xdg-open" in out and "Envoyer" not in out


@pytest.mark.parametrize("said", ["envoie le mail", "envoie-le"])
def test_sending_asks_first_and_clicks_only_the_send_button(monkeypatch, said):
    from athena import fileops
    clicked = []
    monkeypatch.setattr(web, "items", lambda: [{"label": "Envoyés", "kind": "", "i": 0, "host": "x"},
                                               {"label": "Envoyer", "kind": "", "i": 1, "host": "x"}])
    monkeypatch.setattr(web, "_call", lambda host, message: clicked.append(message) or {"ok": True})
    e = Engine(dict(DEFAULTS), CMDS)
    try:
        question = execute(e.best_match({"fr": said}), e.cfg, False, env("mail"))
        assert "Envoyer" in question and not clicked and fileops.pending()
        fileops.confirm()
        assert clicked[0] == {"action": "pick", "i": 1}
    finally:
        fileops.clear()


@pytest.mark.parametrize("said", [
    "prépare un nouveau mail pour maman",   # phrase réellement entendue
    "écris un nouveau mail à maman", "nouveau mail pour maman", "prépare un mail pour maman",
])
def test_a_new_mail_for_someone(said, capsys):
    e = Engine(dict(DEFAULTS, emails={"maman": "m@example.org"}), CMDS, dry_run=True)
    said_back = execute(e.best_match({"fr": said}), e.cfg, True, env("konsole"))
    assert "m@example.org" in said_back and "xdg-open" in capsys.readouterr().out


@pytest.mark.parametrize("text,cmd", [
    ("mais tests en objet du mail", "mail.subject"), ("écris réunion en objet", "mail.subject"),
    ("supprime le reste du mail", "mail.trim"), ("efface la signature", "mail.signature"),   # phrases entendues
    ("supprime le fichier signature", "fs.trash"), ("écris coucou", "window.type"),
    ("écris un mail à thibaut objet essai", "mail.write"), ("envoie un mail à thibaut objet du mail essai", "mail.write"),
])
def test_editing_a_draft(text, cmd):
    assert ids("mail", text) == [cmd]
