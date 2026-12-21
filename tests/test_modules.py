"""Modules activables, commandes utilisateur et interface."""
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from athena import config, commands, executor, extensions, ui, usercommands, vocabulary
from athena.config import DEFAULTS, load_config
from athena.engine import Engine
from athena.executor import execute


@pytest.fixture(autouse=True)
def _own_config(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))


@pytest.fixture
def book(monkeypatch):
    """Un type de contacts, comme en ajouterait une extension."""
    monkeypatch.setitem(config.BOOKS, "contacts", {"title": "Contacts", "left": "Nom dit", "right": "Pseudo", "help": ""})
    monkeypatch.setitem(config.DEFAULTS, "contacts", {})


def ids():
    return {c.id for c in commands.load_commands()}


def vpn(**over):
    return {"id": "perso.ping", "phrases": {"fr": ["teste la machine {hote}"]},
            "slots": {"hote": {"type": "choice", "values": {"salon": "192.168.1.11"}}},
            "steps": [{"run": ["ping", "-c1", "{hote}"]}, {"open": "https://exemple.org/?q={hote}"}], **over}


def run(phrase, capsys):
    engine = Engine(dict(DEFAULTS), commands.load_commands(), dry_run=True)
    match = engine.best_match({"fr": phrase})
    said = execute(match, engine.cfg, True)
    return match, said, capsys.readouterr().out


def test_every_module_loads():
    assert [m["id"] for m in commands.modules()] == [*commands.MODULES, *commands.extensions.LOADED]
    assert len(ids()) == len(usercommands.builtin_ids())


def test_disable_module_and_command():
    usercommands.toggle("module", "editing", False)
    usercommands.toggle("command", "volume.up", False)
    assert not {i for i in ids() if i.startswith("writing.")} and "volume.up" not in ids()
    Engine(dict(DEFAULTS), commands.load_commands(), dry_run=True).best_match({"fr": "écris à marie salut"})
    usercommands.toggle("module", "editing", True)
    assert any(i.startswith("writing.") for i in ids())


def extension(tmp_path, monkeypatch, name, code, module=""):
    folder = tmp_path / "ext" / name
    folder.mkdir(parents=True)
    (folder / "extension.py").write_text(code)
    if module:
        (folder / "module.yaml").write_text(module)
    monkeypatch.setenv("ATHENA_EXTENSIONS", str(tmp_path / "ext"))
    monkeypatch.setattr(extensions, "LOADED", {})


def test_extension_adds_a_module_and_handles_its_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(executor, "BEFORE", [])
    extension(tmp_path, monkeypatch, "salut",
              "from athena import executor\n"
              "executor.BEFORE.append(lambda m, *a: 'coucou' if m.command.builtin == 'salut' else None)\n",
              "title: {fr: Salut, en: Hi}\ndescription: {fr: x, en: x}\ncommands:\n"
              "- id: salut.dire\n  builtin: salut\n  phrases: {fr: [dis bonjour au monde]}\n")
    assert run("dis bonjour au monde", capsys)[1] == "coucou"


def test_broken_extension_is_skipped(tmp_path, monkeypatch, capsys):
    extension(tmp_path, monkeypatch, "panne", "1/0\n", "title: {fr: P}\ncommands: []\n")
    assert "volume.up" in ids() and "panne" not in [m["id"] for m in commands.modules()]
    assert "extension panne ignorée" in capsys.readouterr().out


def test_missing_program_hides_module(tmp_path, monkeypatch):
    extension(tmp_path, monkeypatch, "jeu", "",
              "title: {fr: J, en: J}\nrequires: [programme-du-jeu]\ncommands:\n"
              "- id: jeu.quitter\n  exec: [programme-du-jeu]\n  phrases: {fr: [quitte le jeu]}\n")
    assert "jeu.quitter" in ids()
    monkeypatch.setattr(commands, "_which", lambda p: None)
    assert "jeu.quitter" not in ids()


def test_user_command_runs_without_shell(capsys):
    usercommands.save(vpn())
    match, _, out = run("teste la machine salon", capsys)
    assert match.command.id == "perso.ping"
    assert "['ping', '-c1', '192.168.1.11']" in out and "['xdg-open', 'https://exemple.org/?q=192.168.1.11']" in out


def test_unknown_choice_runs_nothing(capsys):
    usercommands.save(vpn())
    _, said, out = run("teste la machine cave", capsys)
    assert "cave" in said and "dry-run" not in out


def test_free_text_is_encoded_in_address(capsys):
    usercommands.save({"id": "perso.recette", "phrases": {"fr": ["trouve la recette {plat}"]},
                       "steps": [{"open": "https://exemple.org/?q={plat}"}]})
    assert "q=tarte+aux+pommes" in run("trouve la recette tarte aux pommes", capsys)[2]


@pytest.mark.parametrize("bad", [
    {"id": "volume.up"}, {"id": "Pas Bon"}, {"phrases": {}}, {"phrases": {"fr": ["{hote}"]}},
    {"steps": []}, {"steps": [{"run": []}]}, {"steps": [{"run": ["{hote}"]}]}, {"steps": [{"type": "{autre}"}]},
    {"steps": [{"keys": "hyper+x"}]}, {"steps": [{"keys": "ctrl+nimporte"}]}, {"steps": [{"wait": 999}]},
    {"steps": [{"shell": "rm"}]}, {"slots": {"hote": {"type": "choice", "values": {}}}},
])
def test_invalid_commands_are_refused(bad):
    with pytest.raises(usercommands.Invalid):
        usercommands.save(vpn(**bad))
    assert usercommands.read() == []


def test_edit_delete_and_reload_stamp():
    before = commands.stamp()
    usercommands.save(vpn())
    assert commands.stamp() != before
    with pytest.raises(usercommands.Invalid):
        usercommands.save(vpn())
    usercommands.save(vpn(id="perso.autre"), previous="perso.ping")
    assert [e["id"] for e in usercommands.read()] == ["perso.autre"]
    usercommands.delete("perso.autre")
    assert "perso.autre" not in ids()


def test_extra_phrases(capsys):
    usercommands.set_phrases("volume.up", {"fr": ["pousse les watts"]})
    assert run("pousse les watts", capsys)[0].command.id == "volume.up"
    with pytest.raises(usercommands.Invalid):
        usercommands.set_phrases("volume.set", {"fr": ["pousse les watts"]})


def test_broken_user_file_does_not_stop_athena(tmp_path):
    path = commands.user_path().with_name("cassé.yaml")
    path.parent.mkdir(parents=True)
    path.write_text("- id: x\n  : [")
    assert "volume.up" in ids()


def test_interface_requires_token_and_local_host():
    server = ui.make_server(dict(DEFAULTS), 0, "secret")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}"

    def call(path, body=None, **headers):
        data = None if body is None else json.dumps(body).encode()
        try:
            with urllib.request.urlopen(urllib.request.Request(base + path, data, headers), timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.read()

    token = {"X-Athena-Token": "secret"}
    try:
        assert call("/")[0] == 200
        assert call("/api/state")[0] == 403
        assert call("/api/command", {"command": vpn()})[0] == 403
        assert call("/api/state", Host="evil.example", **token)[0] == 403
        assert usercommands.read() == []
        assert call("/api/command", {"command": vpn()}, **token)[0] == 200
        assert call("/api/command", {"command": vpn(id="volume.up")}, **token)[0] == 400
        code, body = call("/api/test", {"phrase": "teste la machine salon"}, **token)
        assert code == 200 and json.loads(body)["id"] == "perso.ping"
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("book_name,rows", [
    ("contacts", [["a", ""]]), ("contacts", [["a", "x"], ["A", "y"]]), ("contacts", [["a", "x\ny"]]),
    ("emails", [["a", "pas une adresse"]]), ("autre", []),
])
def test_invalid_people_are_refused(book_name, rows, book):
    with pytest.raises(usercommands.Invalid):
        usercommands.save_people(book_name, rows)
    assert load_config()["contacts"] == {}


def test_contacts_replace_config_without_rewriting_it(book):
    config = commands.settings_path().with_name("config.yaml")
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text("# mes notes\ncontacts: {tibo: ancien}\n")
    before = commands.stamp()
    usercommands.save_people("contacts", [["Kay Bee", "xk_gamer42"], ["", ""]])
    assert load_config()["contacts"] == {"kay bee": "xk_gamer42"}
    assert commands.stamp() != before and config.read_text().startswith("# mes notes")


def test_vocabulary_tables():
    before = commands.stamp()
    assert usercommands.save_table("word_aliases", [["Mais", "mets"], ["", ""]]) == ""
    assert "blorp" in usercommands.save_table("word_aliases", [["mais", "mets"], ["plop", "blorp"]])
    usercommands.save_table("words", [["ANFR", "A N F R"], ["Ludodex", ""]])
    usercommands.save_table("app_aliases", [["Chiôt", "itch"]])
    cfg = load_config()
    assert cfg["word_aliases"] == {"mais": "mets", "plop": "blorp"} and cfg["app_aliases"] == {"chiot": "itch"}
    assert vocabulary.read() == {"ANFR": "a n f r", "Ludodex": ""} and commands.stamp() != before
    shown = {t["id"]: t["rows"] for t in usercommands.tables(cfg)}
    assert shown["words"][0] == ("ANFR", "a n f r") and shown["app_aliases"] == [("chiot", "itch")]


@pytest.mark.parametrize("table,rows", [
    ("word_aliases", [["deux mots", "mets"]]), ("word_aliases", [["mais", ""]]),
    ("word_aliases", [["a", "b"], ["A", "c"]]), ("words", [["", "a n f r"]]), ("words", [["X", ""], ["x", ""]]),
    ("app_aliases", [["itch", ""]]),
])
def test_invalid_vocabulary_is_refused(table, rows):
    with pytest.raises(usercommands.Invalid):
        usercommands.save_table(table, rows)
    assert load_config()["word_aliases"] == {} and vocabulary.read() == {}


def test_extension_declares_a_contact_type_usable_in_a_command(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(config, "BOOKS", dict(config.BOOKS))
    monkeypatch.setattr(config, "DEFAULTS", dict(config.DEFAULTS))
    monkeypatch.setattr(usercommands, "BOOKS", config.BOOKS)
    extension(tmp_path, monkeypatch, "travail", "", "title: {fr: T, en: T}\ncommands: []\n"
              "contacts:\n  clients: {title: Clients}\n  threshold: {title: Piège}\n")
    (tmp_path / "ext/travail/extension.py").unlink()   # du YAML seul suffit
    extensions.load()
    assert config.BOOKS["clients"]["title"] == "Clients" and "threshold" not in config.BOOKS
    usercommands.save_table("clients", [["dupont", "C-42"]])
    usercommands.save({"id": "perso.fiche", "phrases": {"fr": ["montre la fiche de {qui}"]},
                       "slots": {"qui": {"type": "contact", "book": "clients"}},
                       "steps": [{"open": "https://exemple.org/c/{qui}"}]})
    engine = Engine(load_config(), commands.load_commands(), dry_run=True)
    execute(engine.best_match({"fr": "montre la fiche de dupont"}), engine.cfg, True)
    assert "https://exemple.org/c/C-42" in capsys.readouterr().out
    said = execute(engine.best_match({"fr": "montre la fiche de zorglub"}), engine.cfg, True)
    assert "contact" in said and "dry-run" not in capsys.readouterr().out
    with pytest.raises(usercommands.Invalid):
        usercommands.save(vpn(slots={"hote": {"type": "contact", "book": "app_aliases"}}))


def test_bundled_firefox_extension_knows_no_private_service():
    webext = Path(commands.__file__).with_name("webext")
    text = "".join(f.read_text() for f in webext.iterdir()).lower()
    assert not [w for w in ("proton", "nextcloud", "unified-search", "rooster") if w in text]


@pytest.mark.parametrize("said,n", [("je veux le troisième", 3), ("prends le numéro deux", 2), ("i want the third one", 3),
                                    ("je veux de la musique", None)])
def test_choosing_in_a_whole_sentence(said, n):
    from athena import fileops
    assert fileops.spoken_number(said) == n


@pytest.mark.parametrize("said", ["mon cv qui", "mon cv qui est", "mon cv qui se trouve"])
def test_relative_clause_is_not_part_of_the_file_name(said):
    from athena import fileops
    assert fileops._strip_relative(said.split()) == ["mon", "cv"]


@pytest.mark.parametrize("said", ["c'est", "mon c est", "sévit", "cé vé"])
def test_misheard_name_in_a_file_command(said, tmp_path):
    from athena import fileops
    usercommands.save_table("words", [["CV", "sévit"]])
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "CV.pdf").write_text("x")
    assert [p.name for p in fileops.find_entries(said.split(), None, [str(tmp_path / "docs")])] == ["CV.pdf"]


def test_several_heard_forms_for_a_name(tmp_path):
    from athena import fileops
    usercommands.save_table("words", [["CV", "sévit, série, éveille"]])
    (tmp_path / "CV.pdf").write_text("x")
    for said in ("série", "éveille", "sévit"):
        assert [p.name for p in fileops.find_entries([said], None, [str(tmp_path)])] == ["CV.pdf"]


def test_correction_keeps_the_destination():
    from athena import correction
    previous = correction.Request("copie mon série de documents vers téléchargement", "copie",
                                  "série de documents vers téléchargement")
    assert correction.correct("je parle de mon cv", previous) == "copie mon cv de documents vers téléchargement"


def test_the_folder_can_be_answered(tmp_path, monkeypatch):
    from athena import fileops
    (tmp_path / "rapport.txt").write_text("x")
    (tmp_path / "Téléchargements").mkdir()
    cfg = dict(load_config(), search_roots=[str(tmp_path)])
    engine = Engine(cfg, commands.load_commands())
    said = []
    monkeypatch.setattr(engine, "say", lambda text, lang="fr": said.append(text))
    engine.on_utterance({"fr": "athéna copie rapport"})
    assert said[-1] == "Vers quel dossier ?"
    engine.on_utterance({"fr": "téléchargements athéna"})
    fileops.clear()
    assert (tmp_path / "Téléchargements" / "rapport.txt").exists()


@pytest.mark.parametrize("said", ["rapport vers téléchargements il est dans documents",
                                  "rapport téléchargements il est dans documents",
                                  "curriculum vers téléchargements qui se trouve dans documents"])
def test_where_it_is_said_last(said, tmp_path, monkeypatch):
    from athena import fileops
    monkeypatch.setattr(fileops, "xdg_dirs", lambda: {k: tmp_path / v for k, v in (
        ("DOCUMENTS", "Documents"), ("DOWNLOAD", "Téléchargements"), ("DESKTOP", "x"), ("PICTURES", "x"),
        ("MUSIC", "x"), ("VIDEOS", "x"))})
    for name in ("Documents", "Téléchargements"):
        (tmp_path / name).mkdir()
    for name in ("rapport.txt", "CV.pdf"):
        (tmp_path / "Documents" / name).write_text("x")
    cfg = dict(load_config(), search_roots=[str(tmp_path)])
    engine = Engine(cfg, commands.load_commands())
    engine.say = lambda text, lang="fr": print("Athena :", text)
    engine.on_utterance({"fr": "athéna copie " + said})
    assert [p.name for p in (tmp_path / "Téléchargements").iterdir()] == ["CV.pdf" if "curriculum" in said else "rapport.txt"]


def test_a_source_file_does_not_win_over_documents(tmp_path):
    from athena import fileops
    for name in ("cv.py", "CV Jean.pdf"):
        (tmp_path / name).write_text("x")
    assert [p.name for p in fileops.find_entries(["cv"], None, [str(tmp_path)])] == ["CV Jean.pdf", "cv.py"]
    (tmp_path / "CV Jean.pdf").unlink()
    assert [p.name for p in fileops.find_entries(["cv"], None, [str(tmp_path)])] == ["cv.py"]


def test_large_model_listens_and_small_one_guides(tmp_path, monkeypatch):
    from athena import models
    monkeypatch.setattr(models, "models_dir", lambda: tmp_path)
    (tmp_path / "vosk-model-small-fr-0.22").mkdir()
    assert models.find_model("fr", {}) == models.guided_model("fr", {}) == tmp_path / "vosk-model-small-fr-0.22"
    (tmp_path / "vosk-model-fr-0.22").mkdir()
    assert models.find_model("fr", {}).name == "vosk-model-fr-0.22"
    assert models.guided_model("fr", {}).name == "vosk-model-small-fr-0.22"
    assert models.find_model("en", {}) is None


def test_stream_named_after_a_tab(monkeypatch, capsys):
    from athena import audio, executor
    tabs = [{"title": "JimmyBoy - Twitch", "url": "https://www.twitch.tv/jimmyboy", "pos": 1},
            {"title": "Autre - Twitch", "url": "https://www.twitch.tv/autre", "pos": 2}]
    assert executor._tab_named("stream de jimmy boy", tabs) == tabs[0]
    assert executor._tab_named("stream de twitch", tabs) is None      # deux onglets : on ne devine pas
    assert executor._tab_named("la vidéo", tabs) is None


@pytest.mark.parametrize("lang2", ["again", "no"])
def test_no_alone_does_not_repeat_the_last_request(lang2):
    engine = Engine(dict(DEFAULTS), commands.load_commands(), dry_run=True)
    engine.on_utterance({"fr": "athéna monte le volume", "en": ""})
    assert engine.on_utterance({"fr": "non", "en": lang2}) == "ignored"


def test_folder_said_at_the_end_is_the_destination(tmp_path, monkeypatch):
    from athena import fileops
    monkeypatch.setattr(fileops, "xdg_dirs", lambda: {k: tmp_path / v for k, v in (
        ("DOCUMENTS", "Documents"), ("DOWNLOAD", "Téléchargements"), ("DESKTOP", "x"), ("PICTURES", "x"),
        ("MUSIC", "x"), ("VIDEOS", "x"))})
    for name in ("Documents", "Téléchargements"):
        (tmp_path / name).mkdir()
    (tmp_path / "Documents" / "rapport.txt").write_text("x")
    engine = Engine(dict(load_config(), search_roots=[str(tmp_path)]), commands.load_commands())
    engine.say = lambda *a, **k: None
    engine.on_utterance({"fr": "athéna copie mon rapport téléchargements"})
    assert (tmp_path / "Téléchargements" / "rapport.txt").exists()


def test_stream_named_after_a_window(monkeypatch, capsys):
    from athena import audio
    from athena.context import Context
    monkeypatch.setattr(audio, "streams", lambda: [
        {"index": 7, "playing": True, "app": "Firefox", "binary": "firefox", "title": "Radio DEV"}])
    engine = Engine(dict(DEFAULTS), commands.load_commands(), dry_run=True)
    env = Context(windows=[{"wid": 3, "app_id": "firefox", "title": "JimmyBoyyy - Twitch — Mozilla Firefox"}])
    said = execute(engine.best_match({"fr": "coupe le son du stream de jimmy boy"}), engine.cfg, True, env)
    assert "son de l'onglet coupé : Radio DEV" in capsys.readouterr().out and "rien" not in said


def test_channel_name_written_in_one_word():
    from athena import audio
    found = [{"index": i, "playing": True, "app": "Firefox", "binary": "firefox", "title": title}
             for i, title in enumerate(["Radio DEV", "JimmyBoyyy - Twitch"])]
    assert [s["index"] for s in audio.select("stream de jimmy boy", found, dict(DEFAULTS))] == [1]
    assert audio.select("jimmy page", found, dict(DEFAULTS)) == []



def confirmed(cid):
    return next(c.confirm for c in commands.load_commands() if c.id == cid)


def test_confirmation_is_chosen_per_command():
    def shown(cid):
        return next(c["confirm"] for m in ui.state(dict(DEFAULTS))["modules"] for c in m["commands"] if c["id"] == cid)

    ui.post(dict(DEFAULTS), "/api/confirm", {"id": "volume.up", "confirm": True})
    ui.post(dict(DEFAULTS), "/api/confirm", {"id": "system.poweroff", "confirm": False})
    assert confirmed("volume.up") and not confirmed("system.poweroff")
    assert shown("volume.up") and not shown("system.poweroff")
    ui.post(dict(DEFAULTS), "/api/confirm", {"id": "volume.up", "confirm": False})   # retour à l'origine : rien à noter
    assert commands.read_settings()["confirm"] == {"system.poweroff": False}
    usercommands.toggle("module", "discord", False)   # un autre réglage ne l'efface pas
    assert not confirmed("system.poweroff")
    with pytest.raises(usercommands.Invalid):
        usercommands.set_confirm("inconnue", True)
