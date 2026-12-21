"""Noms propres : prononciation, candidats, seconde écoute (la reconnaissance est simulée)."""
import pytest

from athena.engine import normalize

from athena.retrieval import Retriever

from athena import vocabulary
from athena.commands import load_commands
from athena.config import DEFAULTS
from athena.engine import Engine

KNOWN = {"a", "n", "f", "r", "proton", "next", "cloud"}.__contains__


@pytest.mark.parametrize("name,ways", [
    ("ANFR", ["a n f r", "n f r"]), ("Proton", ["proton"]), ("Nextcloud", ["next cloud"]), ("Xyzzyq", []),
])
def test_pronounce(name, ways):
    assert vocabulary.pronounce(name, KNOWN) == ways


def test_names_and_priority():
    assert "France Travail" in vocabulary.names_in("France Travail — votre dossier")
    out = vocabulary.collect({"ANFR": ""}, [], ["Proton " + " ".join(f"Nom{i}" for i in range(600))], ["Athena"])
    assert next(iter(out)) == "ANFR" and len(out) == vocabulary.MAX_NAMES and "Athena" not in out


def test_restore():
    said = {"a n f r": "ANFR"}
    assert vocabulary.restore("athena ouvre le mail de a n f r", said) == "athena ouvre le mail de anfr"
    assert vocabulary.restore("athena monte le volume", said) is None


class Ear:
    def __init__(self, heard, confidence=0.97):
        self.heard, self.confidence, self.calls = heard, confidence, 0

    def known(self, lang, word):
        return KNOWN(word)

    def decode(self, lang, phrases):
        self.calls += 1
        return (self.heard, self.confidence) if lang == "fr" else ("[unk]", 1.0)


@pytest.fixture
def engine(monkeypatch):
    e = Engine(dict(DEFAULTS), load_commands(), dry_run=True)
    monkeypatch.setattr(e, "known_names", lambda *a: {"ANFR": ""})
    return e


FREE = {"fr": "athena ouvre le mail de argent", "en": ""}


def test_second_listen_finds_the_name(engine):
    ear = Ear("athena ouvre le mail de a n f r")
    assert engine.refine(FREE, ear) == {"fr": "athena ouvre le mail de anfr"}


@pytest.mark.parametrize("heard,confidence", [
    ("athena ouvre le mail de a n f r", 0.6), ("athena ouvre [unk] a n f r", 0.99), ("ouvre le mail de a n f r", 0.99),
])
def test_doubtful_second_listen_is_ignored(engine, heard, confidence):
    assert engine.refine(FREE, Ear(heard, confidence)) == FREE


@pytest.mark.parametrize("text", ["athena monte le volume", "ouvre le mail de argent"])
def test_no_second_listen_when_useless(engine, text):
    ear = Ear("athena ouvre le mail de a n f r")
    assert engine.refine({"fr": text}, ear) == {"fr": text} and not ear.calls


def test_command_words_are_not_names():
    _, said = vocabulary.grammar({"Mail": "", "Proton": ""}, "fr", "athena", {"mail", "proton"}.__contains__)
    assert list(said) == ["proton"]


@pytest.mark.parametrize("text,ids", [
    ("va de proton ouvre le mail de anfr", ["window.focus", "page.mail"]),          # phrase réellement entendue
    ("va sur proton clique sur le premier mail", ["window.focus", "page.click"]),
    ("ouvre firefox ferme la fenêtre discord", ["app.open", "cyberrealm.close"]),
])
def test_two_orders_without_et(engine, text, ids):
    plan = engine.plan_compound({"fr": text})
    assert plan and [m.command.id for m in plan] == ids


@pytest.mark.parametrize("text", [
    "cherche comment on ouvre le capot", "écris à paul ouvre la porte", "ouvre le mail de paul",
    "je veux que tu ouvres le terminal",
])
def test_one_order_stays_whole(engine, text):
    assert engine.plan_compound({"fr": text}) is None


def test_mail_order_is_split_from_open(engine):              # phrase réellement entendue
    plan = engine.plan_compound({"fr": "ouvre proton le mail de n f r"})
    assert plan and [m.command.id for m in plan] == ["app.open", "page.mail"]


def test_proton_means_the_tab_before_a_mail(engine, monkeypatch, capsys):
    from athena import context
    tabs = [{"title": "Boite de réception | Proton Mail", "url": "https://mail.proton.me/u/0", "pos": 1,
             "window": 0, "browser": "firefox"}]
    env = context.Context(windows=[{"wid": 1, "app_id": "firefox", "title": "x"}], tabs=tabs, backend="cyberrealm",
                          commands=engine.registry)
    monkeypatch.setattr("athena.context.gather", lambda *a: env)
    monkeypatch.setattr("athena.executor.resolve_app", lambda *a, **k: "proton.vpn.app.gtk")
    monkeypatch.setattr("athena.windows.window_action_wid", lambda *a: None)   # sans le bureau de la machine
    engine.run_command({"fr": "ouvre proton le mail de n f r"})
    out = capsys.readouterr().out
    assert "gtk-launch" not in out and "vérification du titre" in out


def test_music_after_a_tab(engine):                          # phrase réellement entendue
    plan = engine.plan_compound({"fr": "va sur l'onglet de la radio et allume la musique"})
    assert plan and [m.command.id for m in plan] == ["browser.tab.goto", "media.play"]


def test_a_clause_with_its_own_verb_borrows_none(engine):
    assert engine.plan_compound({"fr": "va sur firefox et allume la cafetière"}) is None
    plan = engine.plan_compound({"fr": "ferme l'onglet et l'explorateur de fichiers"})
    assert plan and len(plan) == 2


def test_second_listen_may_not_erase_command_words(engine):
    free = {"fr": "athena va sur le site web de argent"}
    assert engine.refine(free, Ear("athena va sur le mail de a n f r")) == free


@pytest.mark.parametrize("text", ["va sur le site web de ludodex", "ouvre le site de ludo dex"])
def test_website_of(engine, monkeypatch, capsys, text):
    from athena import bookmarks, context
    env = context.Context(commands=engine.registry)
    monkeypatch.setattr("athena.context.gather", lambda *a: env)
    monkeypatch.setattr(bookmarks, "load", lambda key="": [
        {"title": "GitHub - quelqu'un/Ludodex", "url": "https://github.com/quelqu-un/Ludodex"},
        {"title": "Ludodex", "url": "https://ludodex.example.org/"}])
    engine.run_command({"fr": text})
    assert "https://ludodex.example.org/" in capsys.readouterr().out


def test_nextcloud_folder(engine, monkeypatch, capsys):       # phrase réellement entendue
    from athena import bookmarks, context
    monkeypatch.setattr("athena.context.gather", lambda *a: context.Context(commands=engine.registry))
    monkeypatch.setattr(bookmarks, "load", lambda key="": [
        {"title": "Nextcloud", "url": "https://cloud.example.org/apps/dashboard/"}])
    engine.run_command({"fr": "ouvre le dossier vidéo de next claude"})
    assert "https://cloud.example.org/apps/files/files?dir=/ [['video']]" in capsys.readouterr().out
    engine.run_command({"fr": "ouvre le dossier youtube de vidéos de nextcloud"})
    assert "[['videos'], ['youtube']]" in capsys.readouterr().out


def test_french_is_not_reheard_in_english(engine):            # phrase réellement entendue
    class English(Ear):
        def decode(self, lang, phrases):
            return ("athena go to show a n f r", 0.95) if lang == "en" else ("[unk]", 1.0)

    free = {"fr": "athena va dans le dossier machin", "en": "athena them to see you tube"}
    assert engine.refine(free, English("")) == free


@pytest.mark.parametrize("free,heard", [       # phrases réellement entendues, que la seconde écoute abîmait
    ("athéna ouvre le stream deux orateurs sur twitch", "athena ouvre le steam de athena sur twitch"),
    ("athéna ferme steam complètement", "athena ferme steam l'onglet bernard"),
    ("athéna ferme sting complètement", "athena ferme steam mon agenda"),
])
def test_second_listen_does_not_damage_a_sentence(engine, monkeypatch, free, heard):
    names = {"Steam": "", "Athena": "", "bernard": "", "Mon Agenda": "", "Twitch": ""}
    monkeypatch.setattr(engine, "known_names", lambda *a: names)

    class Loud(Ear):
        def known(self, lang, word):
            return True

    assert engine.refine({"fr": free}, Loud(heard)) == {"fr": free}


def test_close_completely_quits(engine, capsys):
    engine.run_command({"fr": "ferme steam complètement"})
    assert "-> apps.quit" in capsys.readouterr().out
    engine.run_command({"fr": "ferme steam"})
    assert "-> cyberrealm.close" in capsys.readouterr().out


def test_twitch_channel(engine, capsys, monkeypatch):
    monkeypatch.setattr(vocabulary, "read", lambda: {"ZeratoR": "zéro tor"})
    engine.run_command({"fr": "ouvre le stream de zerator sur twitch"})
    assert "https://www.twitch.tv/zerator" in capsys.readouterr().out


def test_second_listen_can_fix_a_misheard_app(engine, monkeypatch):
    monkeypatch.setattr(engine, "known_names", lambda *a: {"Steam": ""})

    class Loud(Ear):
        def known(self, lang, word):
            return True

    assert engine.refine({"fr": "athéna ferme sting complètement"}, Loud("athena ferme steam complètement")) \
        == {"fr": "athena ferme steam complètement"}


@pytest.mark.parametrize("shown,clicked,loaded", [
    ([{"i": 0, "kind": "", "label": "Clip : le best of de ZeratoR"}, {"i": 1, "kind": "", "label": "ZeratoR Just Chatting"}],
     ["ZeratoR Just Chatting"], []),
    ([], [], ["https://www.twitch.tv/zerator"]),
])
def test_twitch_goes_through_the_open_tab(monkeypatch, shown, clicked, loaded):
    from athena import executor, fileops, web
    from athena.context import Context
    registry = load_commands()
    seen, opened = [], []
    monkeypatch.setattr(executor.time, "sleep", lambda s: None)
    monkeypatch.setattr(executor.subprocess, "Popen", lambda argv, **k: opened.append(argv))
    monkeypatch.setattr(web, "activate", lambda *a: True)
    monkeypatch.setattr(web, "items", lambda: shown)
    monkeypatch.setattr(web, "click_item", lambda item, *a, **k: (seen.append(item["label"]), fileops.STATUS.update(failed=False)))
    loads = []
    monkeypatch.setattr(web, "navigate", lambda url: loads.append(url) or True)
    env = Context(windows=[{"wid": "1", "class": "firefox", "title": "Twitch"}],
                  tabs=[{"title": "Twitch", "url": "https://www.twitch.tv/", "browser": "firefox"}], commands={c.id: c for c in registry})
    match = Retriever(registry, "fr").search("ouvre le stream de zerator sur twitch")[0]
    executor.execute(match, DEFAULTS, False, env)
    assert (seen, loads) == (clicked, loaded) and not any("twitch.tv/zerator" in " ".join(a) for a in opened)


@pytest.mark.parametrize("heard", ["mais discorde en plein écran", "mais firefox en plein écran"])  # entendu en vrai
def test_fullscreen(engine, capsys, heard):
    engine.run_command({"fr": normalize(heard)})
    assert "-> window.fullscreen" in capsys.readouterr().out


def test_every_name_on_the_page_is_offered_to_the_recogniser(monkeypatch):
    from athena import context, web
    from athena.commands import load_commands
    from athena.config import DEFAULTS
    from athena.engine import Engine
    page = [{"i": i, "kind": "", "label": f"Chaine{i} en direct"} for i in range(200)] + [{"i": 200, "kind": "", "label": "Mynthos"}]
    monkeypatch.setattr(context, "gather", lambda cfg, reg=None: context.Context(page=page))
    monkeypatch.setattr(web, "labels", lambda: [])
    names = Engine(dict(DEFAULTS), load_commands(), dry_run=True).known_names()
    assert "Mynthos" in names and "Chaine150" in names


def test_unknown_names_get_an_approximate_pronunciation():
    from athena.vocabulary import pronounce
    known = {"min", "tos", "jean", "baptiste", "show", "next", "cloud"}.__contains__
    assert pronounce("Mynthos", known) == ["min tos"]
    assert pronounce("JeanBaptisteShow", known) == ["jean baptiste show"]
    assert pronounce("Nextcloud", known) == ["next cloud"]
    assert pronounce("Zzzzz", known) == []
