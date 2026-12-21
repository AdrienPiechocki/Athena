"""Actions dans la page : phrases, cible désignée, relais vers l'extension (simulée)."""
import json
import os
import socket
import threading

import pytest

from athena import fileops, vocabulary, web, webhost
from athena.commands import load_commands
from athena.config import DEFAULTS
from athena.retrieval import Retriever

CMDS = load_commands()
R = {l: Retriever(CMDS, l) for l in ("fr", "en")}


@pytest.mark.parametrize("lang,text,cmd", [
    ("fr", "clique sur le premier mail", "page.click"),
    ("fr", "ouvre le premier mail", "page.mail_nth"),
    ("fr", "ouvre le dernier e-mail", "page.mail_nth"),
    ("fr", "ouvre proton mail", "app.open"),
    ("fr", "ouvre le mail de paul", "page.mail"),
    ("fr", "descends la page", "page.down"),
    ("fr", "page précédente", "page.back"),
    ("en", "click on the first email", "page.click"),
    ("en", "scroll down", "page.down"),
    ("fr", "ouvre le deuxième", "files.open_nth"),
    ("fr", "monte le volume", "volume.up"),
])
def test_phrases(lang, text, cmd):
    found = R[lang].search(text)
    assert found and found[0].command.id == cmd and found[0].score >= 0.6, found[:2]


@pytest.mark.parametrize("spoken,kind,expected", [
    ("premier mail", "", ("mail", 1, [])),
    ("dernier e mail", "mail", ("mail", -1, [])),
    ("paul", "mail", ("mail", 1, ["paul"])),
    ("bouton répondre", "", ("button", 1, ["repondre"])),
    ("troisième vidéo", "", ("video", 3, [])),
    ("envoyer", "", ("", 1, ["envoyer"])),
])
def test_target(spoken, kind, expected):
    t = web.parse_target(spoken, kind)
    assert (t["kind"], t["n"], t["words"]) == expected


@pytest.fixture
def extension(tmp_path, monkeypatch):
    """Vrai hôte et vrai socket ; l'extension est remplacée par des réponses écrites d'avance."""
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    web.socket_dir().mkdir()
    server = socket.socket(socket.AF_UNIX)
    server.bind(str(web.socket_dir() / "web-1.sock"))
    server.listen()
    seen, replies = [], {"find": {"ok": True, "label": "Alice — Bonjour"}, "click": {"ok": True}, "scroll": {"ok": True}}
    to_ext_r, to_ext_w = os.pipe()
    out, inp = os.fdopen(to_ext_w, "wb"), os.fdopen(to_ext_r, "rb")

    def browser():
        while (m := webhost.read_message(inp)) is not None:
            seen.append(m)
            webhost.WAITING[m["id"]].put(replies[m["action"]])

    threading.Thread(target=webhost.serve, args=(server, out), daemon=True).start()
    threading.Thread(target=browser, daemon=True).start()
    fileops.clear()
    yield seen, replies
    server.close()
    out.close()
    fileops.clear()


def test_click_goes_through_the_host(extension):
    seen, _ = extension
    assert web.run("page_click", "premier mail", "fr", False, DEFAULTS) == "Voilà"
    assert [m["action"] for m in seen] == ["find", "click"] and seen[0]["kind"] == "mail"


def test_risky_button_asks_first(extension):
    seen, replies = extension
    replies["find"] = {"ok": True, "label": "Envoyer"}
    assert web.run("page_click", "envoyer", "fr", False, DEFAULTS) == "Cliquer sur « Envoyer » ?"
    assert [m["action"] for m in seen] == ["find"]
    assert fileops.confirm() == "Voilà" and seen[-1]["action"] == "click"


def test_without_extension(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert "extension" in web.run("page_down", "", "fr", False, DEFAULTS)
    assert fileops.STATUS["failed"]


def test_install(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    archive, source = web.install()
    host = json.loads((tmp_path / ".mozilla/native-messaging-hosts/athena_web.json").read_text())
    assert host["allowed_extensions"] == ["athena@local"] and os.access(host["path"], os.X_OK)
    assert archive.exists() and (source / "manifest.json").exists()


def test_spelled_acronym(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    assert web.parse_target("n f r", "mail")["words"] == ["nfr"]
    vocabulary.write({"ANFR": ""})
    assert web.parse_target("n f r", "mail")["words"] == ["anfr"]
