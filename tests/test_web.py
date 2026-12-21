"""Actions dans la page : phrases, cible désignée, relais vers l'extension (simulée)."""
import json
import os
import socket
import threading

import pytest

from athena import fileops, vocabulary, web, webhost, windows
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
    ("fr", "re clique sur le bouton pause", "page.click"),
    ("fr", "reclique sur le bouton pause", "page.click"),
    ("fr", "descends la page", "page.down"),
    ("fr", "clique dans le champ de recherche", "page.click"),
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
    ("dernier e mail", "mail", ("mail", 1, [])),
    ("dernier résultat", "", ("result", -1, [])),
    ("paul", "mail", ("mail", 1, ["paul"])),
    ("bouton répondre", "", ("button", 1, ["repondre"])),
    ("troisième vidéo", "", ("video", 3, [])),
    ("envoyer", "", ("", 1, ["envoyer"])),
    ("champ de recherche", "", ("field", 1, ["recherche"])),
    ("deuxième zone de texte", "", ("field", 2, [])),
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
    seen, replies = [], {"items": {"ok": True, "items": []}, "find": {"ok": True, "label": "Alice — Bonjour"}, "click": {"ok": True}, "scroll": {"ok": True}}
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
    assert [m["action"] for m in seen] == ["items", "find"]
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


@pytest.mark.parametrize("title", ["(2) Boîte de réception | x", "Boite de reception | x"])
def test_unread_counter_is_ignored(title):
    assert windows.without_counter(title).startswith(("Boîte", "Boite"))


def test_tab_is_activated_by_the_extension(extension):
    seen, replies = extension
    replies["activate"] = {"ok": True}
    assert web.activate("https://mail.proton.me/u/0", "Boite") and seen[-1]["url"].startswith("https://mail")
    replies["activate"] = {"error": "page"}           # ancienne extension : on revient au clavier
    assert not web.activate("", "Boite")


@pytest.mark.parametrize("step_after,expected", [([], ""), ([{"keys": "ctrl+w"}], "vérifié")])
def test_goto_uses_the_extension_without_keys(monkeypatch, step_after, expected):
    """Sans touches après : l'extension suffit. Avant Ctrl+W, le titre de la fenêtre reste vérifié."""
    from athena import executor
    checked = []
    monkeypatch.setattr(web, "activate", lambda url, title: True)
    monkeypatch.setattr(windows, "keys", lambda *a: None)
    monkeypatch.setattr(windows, "wait_title", lambda *a, **k: checked.append("vérifié"))
    ctx = {"active_browser": "firefox", "tab": "Boite", "tab_url": "https://mail.proton.me"}
    executor._run_steps([{"switch_tab": "{tab}"}, {"expect_title": "{tab}"}, *step_after], ctx, DEFAULTS, False,
                        executor.MSG["fr"])
    assert "".join(checked) == expected


@pytest.mark.parametrize("app,expected", [("firefox", "page"), ("konsole", "playerctl"), ("", "playerctl")])
def test_go_back_depends_on_the_window(app, expected, capsys):
    from athena import context, executor
    match = R["fr"].search("reviens en arrière")[0]
    assert match.command.id == "page.go_back"
    env = context.Context(windows=[{"wid": 1, "app_id": app, "title": "x"}] if app else [], backend="fakedesk")
    env.active = env.windows[0] if env.windows else None
    executor.execute(match, DEFAULTS, True, env)
    assert expected in capsys.readouterr().out


@pytest.mark.parametrize("app,state,said,system", [
    ("firefox", "ok", "", False), ("firefox", "blocked", "bloque", False), ("firefox", "", "", True),
    ("konsole", "ok", "", True), ("firefox", "press", "", False),
])
def test_play_targets_the_shown_tab(monkeypatch, app, state, said, system):
    from athena import context, executor
    ran = []
    states, pressed = [state, "ok"], []   # après la vraie touche, la lecture a démarré
    monkeypatch.setattr(web, "play", lambda: states.pop(0))
    monkeypatch.setattr(windows, "keys", lambda combo, *a: pressed.append(combo))
    monkeypatch.setattr(executor.shutil, "which", lambda p: p)
    monkeypatch.setattr(executor.subprocess, "Popen", lambda argv, **k: ran.append(argv))
    env = context.Context(windows=[{"wid": 1, "app_id": app, "title": "x"}], backend="fakedesk")
    env.active = env.windows[0]
    out = executor.execute(R["fr"].search("mets la musique")[0], DEFAULTS, False, env)
    assert said in out and ran == ([["playerctl", "play"]] if system else [])
    assert pressed == (["Return"] if state == "press" else [])


PAGE = ["CyberRealm", "Vidéos", "YouTube", "Envoyer", "Nextcloud Talk", "Répondre à tous", "Répondre"]


def shown(kind="file"):
    return [{"i": i, "kind": kind, "label": label, "host": None} for i, label in enumerate(PAGE)]


@pytest.mark.parametrize("said,label", [
    ("cyber realm", "CyberRealm"), ("you tube", "YouTube"), ("video", "Vidéos"), ("next claude talk", "Nextcloud Talk"),
    ("repondre", "Répondre"), ("minecraft", None),
])
def test_heard_words_meet_the_page(said, label):
    hit = web.best_item(said.split(), shown())
    assert (hit and hit["label"]) == label


@pytest.mark.parametrize("text", ["va dans le dossier cyber realm", "ouvre le dossier cyber realm"])
def test_folder_on_the_shown_page(monkeypatch, text):
    from athena import context, executor
    clicked = []
    monkeypatch.setattr(web, "click_item", lambda item, *a, **k: clicked.append(item["label"]) or "Voilà")
    env = context.Context(windows=[{"wid": 1, "app_id": "firefox", "title": "x"}], page=shown(), backend="fakedesk")
    env.active = env.windows[0]
    assert executor.execute(R["fr"].search(text)[0], DEFAULTS, False, env) == "Voilà" and clicked == ["CyberRealm"]


def test_named_button_is_taken_from_the_page(extension):
    seen, replies = extension
    replies["items"] = {"ok": True, "items": [{"i": 4, "kind": "", "label": "Envoyer"}]}
    replies["pick"] = {"ok": True}
    assert web.run("page_click", "envoyer", "fr", False, DEFAULTS) == "Cliquer sur « Envoyer » ?"
    assert fileops.confirm() == "Voilà" and [m["action"] for m in seen] == ["items", "pick", "click"]


def test_opening_a_folder_does_not_wait_for_its_window(monkeypatch):
    ran = []
    monkeypatch.setattr(fileops.shutil, "which", lambda p: p)
    monkeypatch.setattr(fileops.subprocess, "Popen", lambda argv, **k: ran.append(argv))
    monkeypatch.setattr(fileops.subprocess, "run", lambda *a, **k: pytest.fail("bloquerait Athena"))
    fileops._run(["xdg-open", "/tmp"], dry=False)
    assert ran == [["xdg-open", "/tmp"]]


@pytest.mark.parametrize("text,expected", [
    ("ouvre le dossier vidéo de l'ordinateur", "xdg-open"),
])
def test_folder_while_looking_at_nextcloud(monkeypatch, capsys, tmp_path, text, expected):
    from athena import bookmarks, context, executor
    (tmp_path / "Videos").mkdir()
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    monkeypatch.setattr(bookmarks, "load", lambda key="": [{"title": "Nextcloud", "url": "https://cloud.example.org/apps/files/"}])
    env = context.Context(windows=[{"wid": 1, "app_id": "firefox", "title": "Fichiers - Nextcloud"}], backend="fakedesk")
    env.active = env.windows[0]
    executor.execute(R["fr"].search(text)[0], DEFAULTS, True, env)
    assert expected in capsys.readouterr().out


@pytest.mark.parametrize("text", ["ouvre la vidéo test ultimate protocole", "ouvre le fichier test ultimate protocol"])
def test_video_shown_on_the_page(monkeypatch, text):          # phrase réellement entendue
    from athena import context, executor
    clicked = []
    monkeypatch.setattr(web, "click_item", lambda item, *a, **k: clicked.append(item["label"]) or "Voilà")
    monkeypatch.setattr(executor, "resolve_app", lambda *a, **k: None)
    page = [{"i": i, "kind": "file", "label": l, "host": None}
            for i, l in enumerate(["Test Ultimate Protocol - Build Linux .mp4", "Test Ultimate Protocol .mp4"])]
    env = context.Context(windows=[{"wid": 1, "app_id": "firefox", "title": "x"}], page=page, backend="fakedesk")
    env.active = env.windows[0]
    executor.execute(R["fr"].search(text)[0], DEFAULTS, False, env)
    assert clicked == ["Test Ultimate Protocol .mp4"]


@pytest.mark.parametrize("text,cmd", [
    ("joue la vidéo", "media.video_play"), ("appuie sur le bouton play de la vidéo", "media.video_play"),
    ("mets la vidéo en pause", "media.video_pause"), ("mets la musique", "media.play"),
    ("ouvre la vidéo test", "app.open"), ("coupe le son de la vidéo", "stream.mute"),
    ("clique sur le premier mail", "page.click"),
])
def test_video_phrases(text, cmd):
    assert R["fr"].search(text)[0].command.id == cmd


def test_heard_avis_sur():
    from athena.engine import normalize
    assert normalize("avis sur le bouton play") == "appuie sur le bouton play"


@pytest.mark.parametrize("app,said,system", [("firefox", "Aucune vidéo", False), ("konsole", "", True)])
def test_no_video_on_screen(monkeypatch, app, said, system):
    from athena import context, executor
    ran = []
    monkeypatch.setattr(web, "video", lambda *a: "none")
    monkeypatch.setattr(executor.shutil, "which", lambda p: p)
    monkeypatch.setattr(executor.subprocess, "run", lambda argv, **k: ran.append(argv))
    env = context.Context(windows=[{"wid": 1, "app_id": app, "title": "x"}, {"wid": 2, "app_id": "firefox", "title": "y"}],
                          backend="fakedesk")
    env.active = env.windows[0]
    out = executor.execute(R["fr"].search("joue la vidéo")[0], DEFAULTS, False, env)
    assert said in out and ran == ([["playerctl", "play"]] if system else [])


@pytest.mark.parametrize("text,cmd,seconds", [
    ("remet la vidéo au début", "media.video_start", 0),                      # phrases réellement entendues
    ("mais la vidéo à cinq minutes", "media.video_to", 300),
    ("mets la vidéo à une heure et demie", "media.video_to", 5400),
    ("va à deux minutes trente dans la vidéo", "media.video_to", 150),
    ("avance de trente secondes", "media.video_forward", 30),
    ("recule la vidéo de une minute", "media.video_back", 60),
    ("mets la vidéo en pause", "media.video_pause", 0),
    ("joue la vidéo", "media.video_play", 0),
])
def test_seek_phrases(text, cmd, seconds):
    from athena.text import parse_duration, tokenize
    m = R["fr"].search(text)[0]
    assert m.command.id == cmd and (parse_duration(tokenize(str(m.slots.get("what", "")))[1]) or 0) == seconds


def test_seek_without_page_uses_the_system_player(capsys):
    from athena import executor
    executor.execute(R["fr"].search("recule de dix secondes")[0], DEFAULTS, True)
    assert "['playerctl', 'position', '10-']" in capsys.readouterr().out


def test_button_that_is_really_a_link(monkeypatch):   # phrase réellement entendue
    clicked = []
    monkeypatch.setattr(web, "request", lambda m: ("p", {"ok": False, "error": "none"}))
    monkeypatch.setattr(web, "items", lambda: [{"i": 0, "kind": "", "label": "Achievements"}, {"i": 1, "kind": "", "label": "radio-dev"}])
    monkeypatch.setattr(web, "click_item", lambda item, *a, **k: clicked.append(item["label"]) or "")
    web.run("page_click", "bouton radio d eve", "fr", False, DEFAULTS)
    assert clicked == ["radio-dev"]


def test_silent_endings_are_not_heard():   # « ouvre le dossier amie » : entendu, le dossier s'appelle Amis
    found = [{"i": 0, "kind": "file", "label": "Musique"}, {"i": 1, "kind": "file", "label": "Amis"}]
    assert web.best_item(["amie"], found, "file")["label"] == "Amis"
    found.append({"i": 2, "kind": "file", "label": "Amie"})
    assert web.best_item(["amie"], found, "file")["label"] == "Amie"   # le nom exact passe devant


@pytest.mark.parametrize("text,cmd,slots", [
    ("écris bonjour à tous dans le champ message", "page.type", {"text": "bonjour à tous", "what": "message"}),
    ("tape chaton dans la barre de recherche", "page.type", {"text": "chaton", "what": "recherche"}),
    ("écris rendez vous dans le parc dans la zone de texte", "page.type_field", {"text": "rendez vous dans le parc"}),
    ("tape chaton", "window.type", {"text": "chaton"}),
    ("remplace pokémon par minecraft", "page.replace", {"old": "pokémon", "new": "minecraft"}),
    ("enlève pokémon et mets minecraft", "page.replace", {"old": "pokémon", "new": "minecraft"}),
    ("enlève la recherche", "page.search_clear", {}),
    ("retire la recherche", "page.search_clear", {}),
    ("retire minecraft", "page.remove", {"old": "minecraft"}),
    ("retire le mot minecraft", "page.remove", {"old": "minecraft"}),
    ("enlève minecraft de la barre de recherche", "page.remove", {"old": "minecraft"}),
    ("retire le texte de la barre de recherche", "page.clear", {}),
    ("vide le champ message", "page.clear_named", {"what": "message"}),
])
def test_write_in_a_field(text, cmd, slots):
    found = R["fr"].search(text)[0]
    assert (found.command.id, found.slots) == (cmd, slots)


@pytest.mark.parametrize("app,what,clicked,typed", [
    ("firefox", "message", [1], ["salut"]), ("firefox", "", [0], ["salut"]),
    ("firefox", "adresse", [], []), ("konsole", "message", [1], ["salut"]), ("vesktop", "message", [], []),
])
def test_typing_goes_to_the_named_field(monkeypatch, app, what, clicked, typed):
    from athena import context, executor, situation
    monkeypatch.setitem(situation.APPS, "chat", {"vesktop"})   # déclaré d'ordinaire par l'extension Discord
    monkeypatch.setattr(executor.time, "sleep", lambda s: None)
    done, written = [], []
    fields = [{"i": 0, "kind": "field", "label": "Recherche"}, {"i": 1, "kind": "field", "label": "Envoyer un message"}]
    monkeypatch.setattr(web, "items", lambda: fields)
    monkeypatch.setattr(web, "click_item", lambda item, *a, **k: done.append(item["i"]) or fileops.STATUS.update(failed=False))
    monkeypatch.setattr(windows, "window_action_wid", lambda *a: None)
    monkeypatch.setattr(web, "select_field", lambda item: None)
    monkeypatch.setattr(windows, "type_text", lambda text, *a: written.append(text))
    env = context.Context(windows=[{"wid": 1, "app_id": app, "title": "x"}, {"wid": 2, "app_id": "firefox", "title": "y"}],
                          backend="fakedesk")
    env.active = env.windows[0]
    executor._page_type("salut", what, DEFAULTS, False, env, "fr", executor.MSG["fr"])
    assert (done, written) == (clicked, typed)


@pytest.mark.parametrize("text", ["retire le son", "enlève le mode avion", "retire la sourdine"])
def test_remove_leaves_other_requests_alone(text):
    assert "page.remove" not in [m.command.id for m in R["fr"].search(text)]


@pytest.mark.parametrize("action,labels,clicked", [
    ("play", ["Liste de lecture", "Lecture ou pause"], ["Lecture ou pause"]), ("pause", ["Lecture ou pause"], ["Lecture ou pause"]),
    ("play", ["Liste de lecture", "Playlists"], []),
])
def test_without_video_the_page_button_is_pressed(monkeypatch, action, labels, clicked):
    from athena import context, executor
    done = []
    monkeypatch.setattr(web, "video", lambda *a: "none")
    monkeypatch.setattr(web, "items", lambda: [{"i": i, "kind": "", "label": x} for i, x in enumerate(labels)])
    monkeypatch.setattr(web, "click_item",
                        lambda item, *a, **k: done.append(item["label"]) or fileops.STATUS.update(failed=False))
    env = context.Context(windows=[{"wid": 1, "app_id": "firefox", "title": "x"}], backend="fakedesk")
    env.active = env.windows[0]
    said = executor._video(action, 0, DEFAULTS, False, env, executor.MSG["fr"])
    assert done == clicked and (said == "") == bool(clicked)
    env.windows.append({"wid": 2, "app_id": "konsole", "title": "y"})
    env.active, done[:] = env.windows[1], []
    if clicked:   # « appuie sur le bouton … » depuis le terminal
        executor._video(action, 0, DEFAULTS, False, env, executor.MSG["fr"], button=True)
        assert done == clicked


def test_deafness_is_explained_once(capsys):
    from athena import speech
    health = speech.Health()
    health.no_audio(), health.no_audio()
    health.audio(speech.LATE, lambda: "")
    for _ in range(speech.ENDLESS):
        health.audio(0, lambda: "la radio chante")
    out = capsys.readouterr().out
    assert out.count("micro") == 1 and out.count("retard") == 1 and out.count("la radio chante") == 1


@pytest.mark.parametrize("text", ["athéna mais l'audio à trois secondes", "mets l'audio à trois secondes"])
def test_seeking_in_a_sound(text):   # la première : réellement entendue
    from athena.engine import normalize
    found = R["fr"].search(normalize(text).replace("athéna ", ""))[0]
    assert (found.command.id, found.slots) == ("media.video_to", {"what": "trois secondes"})


@pytest.mark.parametrize("text,clicked", [("va sur l'onglet flash info", ["📰 Flash info"]),
                                          ("va sur l'onglet météo marine", []), ("ferme l'onglet flash info", [])])
def test_tab_drawn_in_the_page(monkeypatch, text, clicked):   # phrase réellement entendue
    from athena import context, executor, windows
    done = []
    monkeypatch.setattr(web, "items", lambda: [{"i": 0, "kind": "", "label": "📰 Flash info"}])
    monkeypatch.setattr(web, "click_item", lambda item, *a, **k: done.append(item["label"]) or "Voilà")
    monkeypatch.setattr(windows, "window_action_wid", lambda *a: None)
    env = context.Context(windows=[{"wid": 1, "app_id": "konsole", "title": "x"}, {"wid": 2, "app_id": "firefox", "title": "Radio DEV"}],
                          tabs=[{"title": "Radio DEV", "url": "https://radio.dev", "browser": "firefox", "pos": 1, "window": 0}],
                          backend="fakedesk")
    env.active = env.windows[0]
    out = executor.execute(R["fr"].search(text)[0], DEFAULTS, False, env)
    assert done == clicked and out == ("Voilà" if clicked else "Je ne trouve pas cet onglet")


@pytest.mark.parametrize("text,app,found", [
    ("génère le flash info du jour", "firefox", True),          # phrase réellement entendue
    ("génère le flash du jour", "konsole", True),
    ("génère le flash info du jour", "vesktop", False),
    ("génère le rapport du jour", "firefox", False),
    ("efface le flash du jour", "firefox", False),
    ("joue le flash du jour", "firefox", True),                 # phrases réellement entendues
    ("joue écouter le flash du jour", "firefox", True),
    ("je veux jouer le flash du jour", "firefox", True),
    ("joue le flash de la semaine", "firefox", False),
])
def test_button_named_by_its_own_verb(text, app, found):
    from athena import context
    from athena.engine import Engine
    from athena.commands import load_commands
    engine = Engine(dict(DEFAULTS), load_commands(), dry_run=True)
    env = context.Context(windows=[{"wid": 1, "app_id": app, "title": "x"}], backend="fakedesk",
                          page=[{"i": 0, "kind": "", "label": "📰 Générer le flash du jour"},
                                {"i": 1, "kind": "", "label": "▶ Écouter le flash du jour"}])
    env.active = env.windows[0]
    match = engine._button_said({"fr": text}, env)
    assert bool(match) == found and (not found or match.command.id == "page.click")


@pytest.mark.parametrize("text,cmd", [("passe à la musique suivante", "media.next"),   # phrase réellement entendue
                                      ("passe au morceau suivant", "media.next"),
                                      ("passe à la chanson précédente", "media.previous"),
                                      ("passe au prochaine audio", "media.next"),
                                      ("passe à l'audio suivant", "media.next"), ("passe à l'audio précédent", "media.previous"),
                                      ("passe sur firefox", "window.focus")])
def test_skip_to_the_next_track(text, cmd):
    assert R["fr"].search(text)[0].command.id == cmd


@pytest.mark.parametrize("said,label", [
    ("bouton plus plus quinze", "+15"), ("bouton plus quinze", "+15"),     # phrases réellement entendues
    ("le bouton avancé de quinze secondes", "+15"), ("bouton moins quinze", "-15"),
    ("bouton plus trente", None), ("bouton plus d'options", None),
])
def test_step_buttons(said, label):
    found = [{"i": 0, "kind": "", "label": "-15"}, {"i": 1, "kind": "", "label": "+15"}]
    assert (web.step_button(said, found) or {}).get("label") == label


def test_correcting_with_pardon():   # phrase réellement entendue
    from athena import correction
    previous = correction.Request("appuie sur le bouton plus quinze", "appuie", "bouton plus quinze")
    fixed = correction.correct("pardon c'était le bouton avancé de quinze secondes", previous)
    assert fixed == "appuie sur le bouton avancé de quinze secondes"


@pytest.mark.parametrize("said,clicked", [("troisième lien", "Reborn Download"),          # phrases réellement entendues
                                          ("bouton vers le wiki", "Pokemon Reborn Wikia")])
def test_links_of_a_search_page(monkeypatch, capsys, said, clicked):
    page = [("", "Page d'accueil"), ("", "pokedex wiki"), ("result", "Reborn - Reborn Evolved"),
            ("result", "Pokemon Reborn Wikia"), ("result", "Reborn Download")]
    monkeypatch.setattr(web, "items", lambda: [{"i": i, "kind": k, "label": l, "host": "p"} for i, (k, l) in enumerate(page)])
    monkeypatch.setattr(web, "click_item", lambda item, *a, **k: print(f"clic : {item['label']}"))

    def request(message):   # ce que la page répond à « le n-ième de cette sorte »
        found = [] if message["words"] else [l for k, l in page if k == message["kind"]]
        return "p", {"ok": True, "label": found[message["n"] - 1]} if found else {"ok": False, "error": "none"}

    monkeypatch.setattr(web, "request", request)
    monkeypatch.setattr(web, "_call", lambda path, m: {"ok": True})
    web.run("page_click", said, "fr", False, DEFAULTS)
    assert capsys.readouterr().out.strip().endswith(f": {clicked}")


@pytest.mark.parametrize("text", ["écris test dans le tchate", "écris test dans le tchat",   # entendu réellement
                                  "tape test dans le chat"])
def test_typing_in_the_chat(text):
    match = R["fr"].search(text)[0]
    assert match.command.id == "page.type_chat" and match.slots == {"text": "test"}


def test_the_chat_field(monkeypatch):
    fields = ["Afficher les résultats de la recherche", "Envoyer un message"]
    monkeypatch.setattr(web, "items", lambda: [{"i": i, "kind": "field", "label": l} for i, l in enumerate(fields)])
    assert web.field("chat")["label"] == "Envoyer un message"


def test_muting_the_stream_spares_the_rest_of_firefox(monkeypatch):   # signalé : tout Firefox était coupé
    from athena import audio, context, executor
    stream = {"index": 1, "playing": True, "app": "Firefox", "binary": "firefox", "title": "Sundae - Twitch"}
    cut, applied = [], []
    monkeypatch.setattr(audio, "streams", lambda: [dict(stream)])
    monkeypatch.setattr(audio, "apply", lambda action, found, *a: applied.extend(found) or True)
    monkeypatch.setattr(web, "tab_sound", lambda mute, title="", words=None: cut.append((mute, title, words)) or True)
    env = context.Context(windows=[{"wid": 1, "app_id": "firefox", "title": "x"}], backend="fakedesk")
    env.active = env.windows[0]
    executor.execute(R["fr"].search("coupe le son du stream")[0], DEFAULTS, False, env)
    assert cut == [(True, "Sundae - Twitch", None)] and not applied
    executor.execute(R["fr"].search("remets le son de twitch")[0], DEFAULTS, False, env)
    assert cut[-1] == (False, "", ["twitch"]) and applied      # le flux aussi : « muet » a pu être retenu


def test_nombre_dans_un_nom():
    """« je parlais de route deux cent un » : ni rang, ni « un » perdu."""
    match = R["fr"].search("appuie sur route deux cent un")[0]
    assert match.slots["what"] == "route deux cent un"
    assert web.parse_target("route deux cent un") == {"kind": "", "n": 1, "words": ["route", "201"]}
    found = [{"i": i, "kind": "link", "label": label} for i, label in enumerate(["Route 20", "Route 201", "Route 202"])]
    assert web.best_item(["route", "201"], found)["label"] == "Route 201"
    assert web.best_item(["route", "203"], found) is None


@pytest.mark.parametrize("text", ["clique sur l'onglet podcast", "appuie sur l'onglet podcast"])
def test_click_on_a_tab(text):
    match = R["fr"].search(text)[0]
    assert (match.command.id, match.slots["tab"]) == ("browser.tab.goto", "podcast")


def test_click_tab_then_play():
    from athena.engine import Engine
    plan = Engine(DEFAULTS, load_commands(), dry_run=True).plan_compound(
        {"fr": "clique sur l'onglet podcasts et joue l'audio"})
    assert [(m.command.id, m.slots) for m in plan] == [("browser.tab.goto", {"tab": "podcasts"}), ("media.play", {})]


@pytest.mark.parametrize("text", ["va au milieu de la page", "milieu de la page"])
def test_middle_of_the_page(text):
    assert R["fr"].search(text)[0].command.id == "page.middle"
