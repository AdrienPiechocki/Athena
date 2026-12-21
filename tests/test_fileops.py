"""Commandes de fichiers, dans un faux dossier personnel."""
import shutil

import pytest

from athena import fileops, memory
from athena.commands import load_commands
from athena.config import DEFAULTS
from athena.engine import Engine
from athena.retrieval import Retriever

CMDS = load_commands()
R = {l: Retriever(CMDS, l) for l in ("fr", "en")}


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / ".config"))
    real = shutil.which   # pas de vraie notification pendant les tests
    monkeypatch.setattr(shutil, "which", lambda p, *a, **k: None if p == "notify-send" else real(p, *a, **k))
    (tmp_path / ".config").mkdir()
    (tmp_path / ".config/user-dirs.dirs").write_text(
        'XDG_DOCUMENTS_DIR="$HOME/Documents"\nXDG_DOWNLOAD_DIR="$HOME/Téléchargements"\n')
    for d in ("Documents", "Téléchargements"):
        (tmp_path / d).mkdir()
    fileops.clear()
    yield tmp_path
    fileops.clear()


def say(engine, text):
    return engine.on_utterance({"fr": text, "en": ""})


@pytest.fixture
def engine(monkeypatch):
    e = Engine(dict(DEFAULTS), CMDS)
    e.said = []
    monkeypatch.setattr(e, "say", lambda text, lang: e.said.append(text))
    monkeypatch.setattr("athena.context.gather", lambda *a: __import__("athena.context").context.Context())
    return e


@pytest.mark.parametrize("lang,text,cmd", [
    ("fr", "copie mon cv du dossier documents vers téléchargements", "fs.copy"),
    ("fr", "déplace la facture vers documents", "fs.move"),
    ("fr", "renomme brouillon en rapport", "fs.rename"),
    ("fr", "supprime le fichier brouillon", "fs.trash"),
    ("fr", "mets le brouillon à la corbeille", "fs.trash"),
    ("fr", "crée un dossier vacances dans documents", "fs.mkdir"),
    ("fr", "liste les fichiers de téléchargements", "fs.list"),
    ("fr", "ouvre le dossier documents", "fs.open"),
    ("fr", "lis le fichier notes", "fs.read"),
    ("fr", "combien pèse le dossier documents", "fs.du"),
    ("fr", "combien d'espace disque reste-t-il", "sys.disk"),
    ("en", "copy my resume from documents to downloads", "fs.copy"),
    ("fr", "ouvre le dossier du premier", "files.reveal_nth"),
    ("fr", "supprime l'onglet twitch", "browser.tab.close"),
    ("fr", "mets le volume à cinquante", "volume.set"),
    ("fr", "ouvre l'explorateur de fichiers", "files.home"),
])
def test_phrases(lang, text, cmd):
    found = R[lang].search(text)
    assert found and found[0].command.id == cmd and found[0].score >= 0.6, found[:2]


@pytest.mark.parametrize("text", [
    "copie mon cv du dossier documents vers téléchargements",
    "copie mon c v de documents dans les téléchargements",
])
def test_copy_single_match(home, engine, text):
    (home / "Documents/CV Jean.pdf").write_text("x")
    say(engine, f"athena {text}")
    assert (home / "Téléchargements/CV Jean.pdf").read_text() == "x"
    assert (home / "Documents/CV Jean.pdf").exists()


def test_several_matches_ask_which(home, engine):
    (home / "Documents/CV").mkdir()
    for n in ("CV Design.pdf", "CV Web.pdf"):
        (home / "Documents/CV" / n).write_text(n)
    say(engine, "athena copie mon cv du dossier documents vers téléchargements")
    assert engine.said[-1].startswith("Il y en a 2") and not list((home / "Téléchargements").iterdir())
    second = fileops.PENDING["options"][1].name
    assert say(engine, "le deuxième") == "executed"      # sans redire « Athena »
    assert [p.name for p in (home / "Téléchargements").iterdir()] == [second]
    assert not fileops.pending()


def test_never_overwrites(home, engine):
    (home / "Documents/notes.txt").write_text("neuf")
    (home / "Téléchargements/notes.txt").write_text("ancien")
    say(engine, "athena copie notes de documents vers téléchargements")
    assert "existe déjà" in engine.said[-1]
    assert (home / "Téléchargements/notes.txt").read_text() == "ancien"


def test_move_needs_confirmation(home, engine):
    src = home / "Documents/lettre de motivation.txt"
    src.write_text("x")
    say(engine, "athena déplace la lettre de motivation vers téléchargements")
    assert engine.said[-1] == "Déplacer lettre de motivation.txt dans Téléchargements ?" and src.exists()
    assert say(engine, "non") == "cancelled" and src.exists()
    say(engine, "athena déplace la lettre de motivation vers téléchargements")
    assert say(engine, "oui") == "executed" and not src.exists()
    assert (home / "Téléchargements" / src.name).exists()


def test_rename_keeps_extension(home, engine):
    (home / "Documents/brouillon.odt").write_text("x")
    say(engine, "athena renomme brouillon en rapport final")
    say(engine, "oui")
    assert (home / "Documents/rapport final.odt").exists()


def test_trash_uses_gio_after_confirmation(home, engine, monkeypatch):
    (home / "Documents/brouillon.txt").write_text("x")
    ran = []
    monkeypatch.setattr(fileops, "_run", lambda argv, dry: ran.append(argv))
    say(engine, "athena supprime le fichier brouillon")
    assert not ran
    say(engine, "oui")
    assert ran == [["gio", "trash", "--", str(home / "Documents/brouillon.txt")]]


def test_main_folders_are_protected(home, engine):
    say(engine, "athena supprime le dossier documents")
    assert not fileops.pending() and (home / "Documents").exists()


def test_mkdir_touch_list_read(home, engine):
    say(engine, "athena crée un dossier vacances dans documents")
    assert (home / "Documents/vacances").is_dir()
    say(engine, "athena crée un fichier liste dans le dossier vacances")
    assert (home / "Documents/vacances/liste").is_file()
    say(engine, "athena liste les fichiers de documents")
    assert engine.said[-1] == "1 éléments dans Documents : vacances"
    (home / "Documents/memo.txt").write_text("acheter du pain\n")
    say(engine, "athena lis le fichier memo")
    assert engine.said[-1] == "acheter du pain"


@pytest.mark.parametrize("name", ["disk", "memory", "uptime", "kernel"])
def test_system_info(home, name):
    said = fileops.run(f"sys_{name}", "", DEFAULTS, "fr", False, None, None)
    assert said and said != fileops.MSG["fr"]["failed"]


def test_new_command_drops_the_question(home, engine):
    for n in ("cv design.pdf", "cv web.pdf"):
        (home / "Documents" / n).write_text("x")
    say(engine, "athena copie cv vers téléchargements")
    assert say(engine, "bonjour à tous") == "ignored" and fileops.pending()
    say(engine, "athena espace disque")
    assert not fileops.pending()


@pytest.mark.parametrize("text,expected", [
    ("maintenant ouvre le", "maintenant ouvre cela"),
    ("tu peux l'ouvrir", "tu peux ouvrir cela"),
    ("copie le sur le bureau", "copie cela sur le bureau"),
    ("open it", "open cela"),
    ("ouvre le terminal", "ouvre le terminal"),
    ("mets le volume à dix", "mets le volume à dix"),
    ("envoie le", "envoie le"),
])
def test_pronouns(text, expected):
    assert memory.refer(text) == expected


@pytest.fixture
def opened(monkeypatch):
    ran, real = [], fileops._run
    monkeypatch.setattr(fileops, "_run",
                        lambda argv, dry: ran.append(argv[1]) if argv[0] == "xdg-open" else real(argv, dry))
    return ran


def test_open_it_after_copy(home, engine, opened):
    (home / "Documents/CV Jean.pdf").write_text("x")
    say(engine, "athena copie mon cv de documents vers téléchargements")
    copy = str(home / "Téléchargements/CV Jean.pdf")
    assert say(engine, "maintenant ouvre le") == "executed"      # sans redire « Athena »
    assert say(engine, "athena ouvre le cv que tu as copié") == "executed"
    say(engine, "athena ouvre son dossier")
    assert opened == [copy, copy, str(home / "Téléchargements")]


def test_followup_is_narrow(home, engine, opened):
    (home / "Documents/notes.txt").write_text("x")
    say(engine, "athena copie notes de documents vers téléchargements")
    assert say(engine, "ouvre le") == "ignored"
    assert say(engine, "maintenant on mange") == "ignored"
    engine.followup_until = 0
    assert say(engine, "maintenant ouvre le") == "ignored" and not opened


def test_copy_and_open_waits_for_the_choice(home, engine, opened):
    for n in ("cv design.pdf", "cv web.pdf"):
        (home / "Documents" / n).write_text("x")
    say(engine, "athena copie cv vers téléchargements et ouvre le")
    assert fileops.pending() and not opened
    say(engine, "le premier")
    assert opened == [str(p) for p in (home / "Téléchargements").iterdir()]


def test_it_can_be_moved_and_trashed(home, engine):
    say(engine, "athena crée un fichier brouillon dans documents")
    say(engine, "athena déplace le vers téléchargements")
    say(engine, "oui")
    assert (home / "Téléchargements/brouillon").exists()
    say(engine, "athena supprime le")
    assert engine.said[-1] == "Mettre brouillon à la corbeille ?"
    say(engine, "non")
    (home / "Téléchargements/brouillon").unlink()
    say(engine, "athena ouvre le")
    assert engine.said[-1] == "brouillon n'existe plus"


def test_nothing_in_memory(home, engine, opened):
    say(engine, "athena ouvre le")
    assert engine.said[-1] == "Je n'ai pas de fichier en mémoire" and not opened


def test_dry_run_does_not_write_memory(home):
    (home / "Documents/notes.txt").write_text("x")
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True)
    e.run_command({"fr": "copie notes de documents vers téléchargements et ouvre le"})
    assert memory.last() == home / "Téléchargements/notes.txt" and not memory.path().exists()


@pytest.mark.parametrize("text", ["lance la vidéo de cyber realm", "ouvre la vidéo cyber realm"])  # entendu en vrai
def test_local_video_by_name(home, engine, opened, monkeypatch, text):
    monkeypatch.setattr("athena.executor.resolve_app", lambda *a, **k: None)
    (home / "Videos").mkdir()
    for n in ("CyberRealm.mp4", "CyberRealm.fr.srt", "CyberRealm.description.txt"):
        (home / "Videos" / n).write_text("x")
    say(engine, f"athena {text}")
    assert opened == [str(home / "Videos/CyberRealm.mp4")] and engine.said[-1] == "J'ouvre CyberRealm.mp4"
    assert memory.last() == home / "Videos/CyberRealm.mp4"


@pytest.mark.parametrize("said", ["un nul athéna", "athéna un nul"])   # « annule », entendu en vrai
def test_a_misheard_cancel_is_not_the_first_choice(said):
    from athena import fileops
    from athena.engine import Engine
    chosen = []
    fileops._ask("choice", "fr", 30, options=["a", "b"], then=chosen.append)
    assert Engine(dict(DEFAULTS), [], dry_run=True).on_utterance({"fr": said}) == "cancelled"
    assert not chosen and not fileops.pending()


def test_go_through_folders_one_after_the_other(tmp_path):   # « va dans le dossier Musique puis Jeux vidéo »
    for path in ("Musique/Jeux vidéo/Zelda", "Amis", "Jeux vidéo"):
        (tmp_path / path).mkdir(parents=True)
    find = lambda text: fileops.find_dir(text.split(), [str(tmp_path)])
    assert find("musique puis jeux vidéo") == tmp_path / "Musique/Jeux vidéo"   # pas celui de la racine
    assert find("Musique puis dans le dossier jeux vidéo ensuite zelda") == tmp_path / "Musique/Jeux vidéo/Zelda"
    assert find("musique puis amis") is None   # jamais un dossier d'ailleurs


@pytest.mark.parametrize("said,expected", [   # la première : réellement entendue
    ("ouvre l'explorateur de fichiers puis va dans le dossier musique et playlists",
     "ouvre l'explorateur de fichiers puis va dans le dossier musique dedans playlists"),
    ("va dans le dossier musique puis jeux vidéo", "va dans le dossier musique dedans jeux vidéo"),
    ("ouvre le dossier musique et ferme firefox", "ouvre le dossier musique et ferme firefox"),
    ("ouvre le dossier musique et le dossier images", "ouvre le dossier musique et le dossier images"),
])
def test_and_goes_into_the_folder(engine, said, expected):
    assert engine._attachments(said) == expected


def test_the_shown_folder_comes_first(tmp_path, monkeypatch):
    for path in ("Musique/Playlists", "Ailleurs/Playlist"):
        (tmp_path / path).mkdir(parents=True)
    opened = []
    monkeypatch.setattr(fileops, "_run", lambda args, dry: opened.append(args[-1]))
    monkeypatch.setattr(fileops, "LAST_DIR", [])
    base = fileops.shown_dir("Musique", [str(tmp_path)])
    if base != tmp_path / "Musique":   # ~/Musique existe sur la machine : c'est le dernier ouvert qui fait foi
        fileops.LAST_DIR[:] = [tmp_path / "Musique"]
        base = fileops.shown_dir("Musique", [str(tmp_path)])
    assert base == tmp_path / "Musique"
    assert fileops.open_below("playlist", base, False) and opened == [str(tmp_path / "Musique/Playlists")]
    assert not fileops.open_below("documents", base, False)   # pas ici : la recherche habituelle s'en charge


def test_a_folder_of_the_music_in_the_explorer(engine, tmp_path, monkeypatch):   # réellement entendue
    said = engine._attachments("ouvre le dossier playlist des musiques de l explorateur de fichiers")
    assert said == "ouvre le dossier playlist des musiques"
    for path in ("Musique/Playlist", "Vidéos/Playlist", "Salle des fêtes"):
        (tmp_path / path).mkdir(parents=True)
    dirs = dict(fileops.xdg_dirs(), MUSIC=tmp_path / "Musique")
    monkeypatch.setattr(fileops, "xdg_dirs", lambda: dirs)
    find = lambda text: fileops.find_dir(text.split(), [str(tmp_path)])
    assert find("playlist des musiques") == tmp_path / "Musique/Playlist"
    assert find("salle des fêtes") == tmp_path / "Salle des fêtes"   # « des » dans un nom reste un nom


@pytest.mark.parametrize("said,cmd", [   # la première : réellement entendue
    ("ouvre le septième fichier", "fs.nth_file"), ("ouvre le premier fichier", "fs.nth_file"),
    ("ouvre le dernier fichier", "fs.last"), ("ouvre le troisième dossier", "fs.nth_dir"),   # « dernier » : inchangé
    ("ouvre le fichier rapport", "files.open_named"), ("ouvre le dossier playlist", "fs.open"),
    ("ouvre le deuxième", "files.open_nth"),
])
def test_nth_in_the_shown_folder(engine, said, cmd):
    assert engine.best_match({"fr": said}, ("files", "window")).command.id == cmd


def test_nth_is_counted_by_name(tmp_path, monkeypatch):
    for name in ("piste 10.mp3", "Piste 2.mp3", "piste 1.mp3", ".cache"):
        (tmp_path / name).write_text("")
    (tmp_path / "Album").mkdir()
    monkeypatch.setattr(fileops, "_run", lambda args, dry: None)
    monkeypatch.setattr(fileops, "LAST_DIR", [])
    assert fileops.nth(tmp_path, "deuxième", False, False).name == "Piste 2.mp3"
    assert fileops.nth(tmp_path, "dernier", False, False).name == "piste 10.mp3"
    assert fileops.nth(tmp_path, "premier", True, False).name == "Album"
    assert fileops.nth(tmp_path, "septième", False, False) is None
