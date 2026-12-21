"""La fenêtre devant vous départage les demandes, y compris au fil d'une phrase enchaînée."""
import pytest

from athena import context, situation
from athena.commands import load_commands
from athena.config import DEFAULTS
from athena.engine import Engine
from athena.executor import execute

CMDS = load_commands()
APPS = {"youtube": "firefox", "wiki": "firefox", "mail": "firefox", "konsole": "org.kde.konsole",
        "dolphin": "org.kde.dolphin", "discord": "discord", "mpv": "mpv"}
TITLES = {"youtube": "(3) YouTube — Mozilla Firefox", "wiki": "Chat — Wikipédia — Mozilla Firefox",
          "mail": "Boîte de réception | Proton Mail — Mozilla Firefox", "dolphin": "Téléchargements — Dolphin"}


def env(scene):
    w = {"wid": 1, "app_id": APPS[scene], "title": TITLES.get(scene, scene)}
    other = {"wid": 2, "app_id": "obs", "title": "OBS"}
    return context.Context(windows=[w, other], active=w, backend="cyberrealm")


def understood(scene, text, lang="fr"):
    """[(commande, valeurs)] de ce qu'Athena ferait devant cette fenêtre."""
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True)
    kinds = situation.kinds(env(scene))
    plan = e.plan_compound({lang: text}, kinds) or [e.best_match({lang: text}, kinds)]
    return [(m.command.id, m.slots) if m else None for m in plan]


def ids(scene, text, lang="fr"):
    return [x and x[0] for x in understood(scene, text, lang)]


def test_kinds():
    assert situation.kinds(env("youtube")) == ("youtube", "video", "browser", "window")
    assert situation.kinds(env("wiki")) == ("wikipedia", "browser", "window")
    assert situation.kinds(env("konsole")) == ("terminal", "window")
    assert situation.kinds(context.Context()) == ()


@pytest.mark.parametrize("scene,text,cmd", [
    ("youtube", "mets en pause", "media.video_pause"), ("mpv", "mets en pause", "media.pause"),
    ("youtube", "cherche des crêpes", "web.search.youtube"), ("wiki", "cherche les lions", "web.search.wikipedia"),
    ("konsole", "cherche les lions", "web.search"), ("youtube", "cherche les lions sur wikipédia", "web.search.wikipedia"),
    ("youtube", "cherche le fichier rapport", "files.search"),
    ("youtube", "suivant", "video.next"), ("youtube", "descends", "page.down"), ("konsole", "descends", None),
    ("youtube", "recharge", "window.reload"), ("youtube", "ferme", "window.closetab"),
    ("konsole", "ferme", "context.close_active"), ("youtube", "ferme firefox", "cyberrealm.close"),
    ("mail", "ouvre le premier", "page.mail_nth"), ("konsole", "ouvre le premier", "files.open_nth"),
    ("discord", "écris salut tout le monde", "window.type"), ("discord", "écris à kaybee salut", "discord.write"),
    ("dolphin", "retour", "files.go_back"), ("konsole", "mets en plein écran", "window.fullscreen_here"),
    ("youtube", "mets firefox en plein écran", "window.fullscreen"),
])
def test_window_in_front_decides(scene, text, cmd):
    assert ids(scene, text) == [cmd]


def test_english():
    assert ids("youtube", "search for cats", "en") == ["web.search.youtube"]


@pytest.mark.parametrize("scene,text,cmds", [
    ("konsole", "ouvre youtube puis cherche des chats", ["app.open", "web.search.youtube"]),
    ("konsole", "va sur youtube cherche des chats et clique sur la première vidéo",
     ["window.focus", "web.search.youtube", "page.click"]),
    ("youtube", "clique sur la première vidéo et mets-la en plein écran", ["page.click", "window.fullscreen_here"]),
    ("mail", "ouvre le premier mail puis descends", ["page.mail_nth", "page.down"]),
    ("dolphin", "va dans mes mails et ouvre le premier", ["window.focus", "page.mail_nth"]),
    ("konsole", "nouvel onglet et tape ls", ["window.newtab", "window.type"]),
    ("youtube", "cherche des chats puis clique sur la première vidéo", ["web.search.youtube", "page.click"]),
])
def test_chains(scene, text, cmds):
    assert ids(scene, text) == cmds


def test_and_inside_a_search_is_kept():
    assert understood("youtube", "cherche tom et jerry") == [("web.search.youtube", {"query": "tom et jerry"})]


def run(scene, text, capsys):
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True)
    m = e.best_match({"fr": text}, situation.kinds(env(scene)))
    said = execute(m, e.cfg, True, env(scene))
    return said, capsys.readouterr().out


@pytest.fixture
def desk(monkeypatch):
    from athena import desktop, windows
    acted = []

    class Fake:
        name, caps = "cyberrealm", ("focus", "close")
        def windows(self): return env("youtube").windows
        def act(self, action, wid, dry=False): acted.append((action, wid))
        def find(self, targets): return windows.match_window(self.windows(), targets)
    monkeypatch.setattr(desktop, "get", lambda cfg: Fake())
    monkeypatch.setattr(windows, "cyberrealm_available", lambda: False)
    monkeypatch.setattr(windows, "keys", lambda combo, cfg, dry=False: acted.append(("keys", combo)))
    return acted


def test_full_screen_of_a_video_is_the_f_key(desk, capsys):
    run("youtube", "mets en plein écran", capsys)
    assert desk == [("focus", 1), ("keys", "f")]


def test_close_all_but_never_closes_everything_on_a_misheard_name(desk, capsys):
    said, _ = run("youtube", "ferme tout sauf zorglub", capsys)
    assert not desk and "zorglub" in said
    run("youtube", "ferme tout sauf firefox", capsys)
    assert desk == [("close", 2)]
    assert Engine(dict(DEFAULTS), CMDS).registry["window.close_all_but"].confirm


def test_new_folder_goes_in_the_folder_shown(monkeypatch, tmp_path, capsys):
    from athena import fileops
    monkeypatch.setattr(fileops, "xdg_dirs", lambda: {"DOWNLOAD": tmp_path / "Téléchargements"})
    (tmp_path / "Téléchargements").mkdir()
    _, out = run("dolphin", "crée un dossier vacances", capsys)
    assert str(tmp_path / "Téléchargements" / "vacances") in out


def test_nothing_is_typed_in_the_wrong_window(desk, capsys):
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True)
    m = e.best_match({"fr": "tape ls"})
    late = env("dolphin")
    late.kinds = ("terminal", "window")      # le terminal demandé juste avant n'est pas encore devant
    assert execute(m, e.cfg, True, late) and not desk


@pytest.mark.parametrize("text,cmd", [
    ("mais la musique précédente", "media.previous"), ("remets la chanson précédente", "media.previous"),
    ("mets la musique suivante", "media.next"), ("mets la musique", "media.play"),
])
def test_previous_or_next_music_is_not_play(text, cmd):
    for scene in ("youtube", "konsole"):
        assert ids(scene, text) == [cmd]


@pytest.mark.parametrize("text,cmd", [
    ("mais le sang sur le stream", "stream.unmute"), ("mets le son sur le stream", "stream.unmute"),
    ("remets le son de discord", "stream.unmute"), ("coupe le son du stream", "stream.mute"),
    ("mets le son du stream à trente", "stream.volume.set"),
])
def test_sound_of_a_stream(text, cmd):
    assert ids("youtube", text) == [cmd]


def test_unmute_never_mutes(capsys):
    from athena import audio
    audio.apply("unmute", [{"index": 7, "app": "Firefox", "title": "live"}], dry=True)
    out = capsys.readouterr().out
    assert "'7', '0'" in out and "toggle" not in out and "volume" not in out


@pytest.mark.parametrize("source,site", [("stream", ""), ("twitch", "twitch")])
def test_player_muted_in_the_page_has_no_system_stream(monkeypatch, source, site):
    from athena import web
    asked = []
    monkeypatch.setattr(web, "unmute", lambda s="": asked.append(s) or True)
    e = Engine(dict(DEFAULTS), CMDS)
    m = e.best_match({"fr": f"remets le son de {source}"})
    assert execute(m, e.cfg, False, env("youtube")) == "" and asked == [site]


def test_unmuting_an_application_leaves_the_page_alone(monkeypatch):
    from athena import web
    monkeypatch.setattr(web, "unmute", lambda s="": pytest.fail("la page n'est pas visée"))
    e = Engine(dict(DEFAULTS), CMDS)
    assert execute(e.best_match({"fr": "remets le son de discord"}), e.cfg, False, env("youtube"))


def test_eteindre_is_understood():
    assert ids("konsole", "éteindre le wifi") == ["wifi.off"]


@pytest.mark.parametrize("title,said,expected", [
    ("normal minecraft.mp4 - Nextcloud", "ferme la vidéo", ["focus", "clic bouton fermer"]),
    ("normal minecraft.mp4 - Nextcloud", "ferme la vidéo normal minecraft", ["focus", "clic bouton fermer"]),
    ("normal minecraft.mp4 - Nextcloud", "ferme la vidéo de chats", []),
    ("Des chats - YouTube", "ferme la vidéo", ["focus", "ctrl+w"]),
    ("Fichiers - Nextcloud", "ferme la vidéo", []),
])
def test_close_the_video(desk, monkeypatch, title, said, expected):
    from athena import web
    monkeypatch.setattr(web, "run", lambda b, what, *a, **k: desk.append((b, f"clic {what}")) or "Voilà")
    here = env("youtube")
    here.active["title"] = f"{title} — Mozilla Firefox"
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True)
    assert execute(e.best_match({"fr": said}), e.cfg, True, here)
    assert [x[1] if x[0] in ("keys", "page_click") else x[0] for x in desk] == expected


def test_close_the_player_window(desk):
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True)
    execute(e.best_match({"fr": "ferme la vidéo"}), e.cfg, True, env("mpv"))
    assert desk == [("close", 1)]


def test_open_then_close_it_later():
    said = "ouvre la vidéo normal minecraft plus ferme-la après cinq secondes"   # phrase réellement entendue
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True)
    from athena.engine import normalize
    plan = e.plan_compound({"fr": normalize(said)}, situation.kinds(env("youtube")))
    assert [(m.command.id, m.slots, m.delay) for m in plan] == [
        ("app.open", {"app": "vidéo normal minecraft"}, 0), ("cyberrealm.close", {"app": "vidéo normal minecraft"}, 5)]


@pytest.mark.parametrize("said,waits", [
    ("monte le volume dans dix secondes", [10]), ("attends deux minutes puis monte le volume", [120]),
    ("au bout d'une minute baisse le volume", None),
])
def test_delays(said, waits):
    plan = Engine(dict(DEFAULTS), CMDS, dry_run=True).plan_compound({"fr": said})
    if waits:
        assert [m.delay for m in plan] == waits


def test_a_delayed_action_runs_later_and_can_be_cancelled(monkeypatch):
    ran, timers = [], []

    class Timer:
        def __init__(self, seconds, run): self.seconds, self.run, self.off = seconds, run, False; timers.append(self)
        def start(self): pass
        def cancel(self): self.off = True

    monkeypatch.setattr("athena.engine.threading.Timer", Timer)
    monkeypatch.setattr("athena.engine.execute", lambda m, c, d, env=None: ran.append(m.command.id) or "")
    e = Engine(dict(DEFAULTS), CMDS)
    e.on_utterance({"fr": "athena monte le volume dans cinq secondes"})
    assert not ran and timers[0].seconds == 5
    timers[0].run()
    assert ran == ["volume.up"]
    e.on_utterance({"fr": "athena monte le volume dans cinq secondes"})
    assert e.on_utterance({"fr": "athena annule"}) == "cancelled" and timers[1].off
    timers[1].run()
    assert ran == ["volume.up"]


def test_a_confirmed_command_is_never_delayed_nor_run_at_once(monkeypatch):
    monkeypatch.setattr("athena.engine.execute", lambda *a, **k: pytest.fail("exécutée"))
    e = Engine(dict(DEFAULTS), CMDS)
    assert e.on_utterance({"fr": "athena éteins l'ordinateur dans dix minutes"}) in ("unknown",)
    assert not e.pending and not e.timers


@pytest.mark.parametrize("said,cmd", [
    ("avance la vidéo de trente secondes", "media.video_forward"), ("avance la vidéo à trente secondes", "media.video_to"),
    ("avance la vidéo d'une minute", "media.video_forward"), ("recule la vidéo de une minute", "media.video_back"),
    ("mets la vidéo à une minute", "media.video_to"),
])
def test_move_by_or_to(said, cmd):
    assert ids("youtube", said) == [cmd]


def test_delayed_test_notification():
    said = "fait moi une notification de test dans cinq secondes"   # phrase réellement entendue
    plan = Engine(dict(DEFAULTS), CMDS, dry_run=True).plan_compound({"fr": said})
    assert [(m.command.id, m.delay) for m in plan] == [("notify.test", 5)]


@pytest.mark.parametrize("text,cmd", [
    ("minimise discorde", "window.minimize"), ("minimise", "window.minimize_active"),
    ("réduis le volume", "volume.down"), ("réduis la luminosité", "brightness.down"),
])
def test_minimize_phrases(text, cmd):
    assert ids("konsole", text) == [cmd]


@pytest.mark.parametrize("hidden,acted", [(False, [("hide", 1)]), (True, [])])
def test_minimize_never_shows_a_hidden_window(desk, hidden, acted):
    here = env("discord")
    here.windows[0].update(app_id="dev.vencord.Vesktop", hidden=hidden)
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True)
    execute(e.best_match({"fr": "minimise discorde"}), e.cfg, True, here)
    assert desk == acted


def twitch(page):
    here = env("youtube")
    here.active["title"] = "Suivis - Twitch — Mozilla Firefox"
    here.tabs = [{"title": "Suivis - Twitch", "url": "https://www.twitch.tv/directory/following", "pos": 1,
                  "window": 0, "browser": "firefox"}]
    here.page = page
    here.commands = {c.id: c for c in CMDS}
    return here


def test_go_to_the_stream_shown_on_the_page(desk, monkeypatch):
    from athena import web
    clicked = []
    monkeypatch.setattr(web, "click_item", lambda item, *a, **k: clicked.append(item["label"]) or "Voilà")
    page = [{"i": 0, "kind": "", "label": "GALINO⭐ KAIZO NOIR 2 Ironmon"}, {"i": 1, "kind": "", "label": "Mynthos"}]
    e = Engine(dict(DEFAULTS), CMDS)
    assert execute(e.best_match({"fr": "va sur le stream de galino"}), e.cfg, False, twitch(page)) == "Voilà"
    assert clicked == ["GALINO⭐ KAIZO NOIR 2 Ironmon"]


def test_go_to_a_stream_that_is_not_shown(desk, capsys):
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True)
    said = execute(e.best_match({"fr": "va sur le stream de galino"}), e.cfg, True, twitch([]))
    assert "galino" in said and "twitch.tv/galino" in capsys.readouterr().out


@pytest.mark.parametrize("text", ["rafraîchit la page", "rafraichis la page", "rafraîchir la page", "rafraîchis"])
def test_refresh_the_page(text):
    assert ids("youtube", text) == ["window.reload"]


@pytest.mark.parametrize("scene,text,cmd,query", [
    ("konsole", "recherche minecraft sur youtube", "web.search.youtube", "minecraft"),
    ("konsole", "recherche rapport final sur nextcloud", "nextcloud.search", "rapport final"),
    ("konsole", "cherche le fichier rapport sur nextcloud", "nextcloud.search", "rapport"),
    ("youtube", "recherche des chats sur la page", "page.search", "chats"),
])
def test_search_a_site(scene, text, cmd, query):
    (got, slots), = understood(scene, text)
    assert got == cmd and slots["query"].endswith(query)


def test_search_on_nextcloud_loads_its_search_address(desk, monkeypatch):
    from athena import web
    asked = []
    monkeypatch.setattr(web, "navigate", lambda url: asked.append(url) or True)
    monkeypatch.setattr(web, "search", lambda *a: pytest.fail("aucun champ à deviner"))
    here = env("youtube")
    here.active["title"] = "Fichiers - Nextcloud — Mozilla Firefox"
    here.tabs = [{"title": "Fichiers - Nextcloud", "url": "https://cloud.example/index.php/apps/files/files/62",
                  "browser": "firefox", "pos": 1, "window": 0}]
    e = Engine(dict(DEFAULTS), CMDS)
    assert "Nextcloud" in execute(e.best_match({"fr": "recherche pancakes à la banane sur nextcloud"}), e.cfg, False, here)
    assert asked == ["https://cloud.example/index.php/apps/files/search?query=pancakes%20%C3%A0%20la%20banane"]


@pytest.mark.parametrize("text", ["retire la recherche", "efface la recherche", "supprime la recherche"])
def test_clear_a_search_is_not_a_search(text):
    for scene in ("youtube", "konsole"):
        assert ids(scene, text) == ["page.search_clear"]


def test_clear_search_clicks_the_button_of_the_page(monkeypatch):
    from athena import web
    clicked = []
    monkeypatch.setattr(web, "items", lambda: [{"label": "Rechercher des contacts"}, {"label": "Effacer la recherche"}])
    monkeypatch.setattr(web, "click_item", lambda item, *a, **k: clicked.append(item["label"]) or "")
    e = Engine(dict(DEFAULTS), CMDS)
    execute(e.best_match({"fr": "retire la recherche"}), e.cfg, False, env("youtube"))
    assert clicked == ["Effacer la recherche"]


@pytest.mark.parametrize("said,expected", [
    ("joyeux anniversaire à thibaut sur discord", ("kh", "joyeux anniversaire")),   # phrase réellement entendue
    ("thibaut bonne soirée sur discord", ("kh", "bonne soirée")),
    ("martin dis bonjour à thibaut", ("red", "dis bonjour à thibaut")),
    ("bonne année à tous à martin", ("red", "bonne année à tous")),
    ("joyeux anniversaire à zorglub", ("", "joyeux anniversaire à zorglub")),
])
def test_contact_named_after_the_message(said, expected):
    from athena.windows import split_contact
    assert split_contact(said, {"thibaut": "kh", "martin": "red"}) == expected


@pytest.mark.parametrize("said", [
    "envoie un message de test à thibaut sur discord",   # phrase réellement entendue
    "écris un message de test à thibaut", "ouvre la conversation avec thibaut sur discord",
    "affiche ma conversation discord avec thibaut",
])
def test_a_contact_followed_by_the_place(said, monkeypatch, capsys):
    from athena import windows
    typed = []
    monkeypatch.setattr(windows, "type_text", lambda text, *a: typed.append(text))
    monkeypatch.setattr(windows, "keys", lambda *a: None)
    monkeypatch.setattr(windows, "focus", lambda *a: None)
    e = Engine(dict(DEFAULTS, contacts={"thibaut": "kh"}), CMDS, dry_run=True)
    execute(e.best_match({"fr": said}), e.cfg, True, env("discord"))
    assert typed[0] == "kh"


@pytest.mark.parametrize("text,cmd", [
    ("supprime le message", "discord.clear"), ("efface le brouillon", "discord.clear"),
    ("supprime le fichier message", "fs.trash"), ("envoie le message", "discord.send"),
])
def test_delete_the_message_is_not_a_file(text, cmd):
    for scene in ("discord", "konsole"):
        assert ids(scene, text) == [cmd]


def test_clearing_a_draft_never_sends_and_leaves_mails_alone(monkeypatch):
    from athena import windows
    keys = []
    monkeypatch.setattr(windows, "focus", lambda *a: None)
    monkeypatch.setattr(windows, "keys", lambda combo, *a: keys.append(combo))
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True)
    m = e.best_match({"fr": "supprime le message"})
    execute(m, e.cfg, True, env("discord"))
    assert keys == ["ctrl+a", "Delete"]
    execute(m, e.cfg, True, env("mail"))
    assert keys == ["ctrl+a", "Delete"]


@pytest.mark.parametrize("text,cmd", [
    ("écrit coucou ceci est un test", "window.type"),   # phrase réellement entendue
    ("écris bonjour à tous", "window.type"), ("écris thibaut salut", "discord.write"),
    ("écris à zorglub salut", "discord.write"), ("écrit à thibaut salut", "discord.write"),
])
def test_write_without_a_recipient_is_typing(text, cmd):
    e = Engine(dict(DEFAULTS, contacts={"thibaut": "kh"}), CMDS, dry_run=True)
    for scene in ("youtube", "mail", "konsole"):
        assert e.best_match({"fr": text}, situation.kinds(env(scene))).command.id == cmd


def doing(scene, *activity):
    e = env(scene)
    e.activity = activity
    return situation.kinds(e)


@pytest.mark.parametrize("activity,text,cmd", [
    ("writing", "à la ligne", "writing.newline"), ("writing", "efface le dernier mot", "writing.delete_word"),
    ("writing", "annule ça", "writing.undo"), ("writing", "nouveau paragraphe", "writing.paragraph"),
    ("watching", "pause", "media.video_pause"), ("watching", "reprends", "media.video_play"),
    ("watching", "avance", "video.skip_forward"), ("watching", "recule", "video.skip_back"),
    ("watching", "avance de 30 secondes", "media.video_forward"),
])
def test_what_you_are_doing_comes_first(activity, text, cmd):
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True)
    assert e.best_match({"fr": text}, doing("youtube", activity)).command.id == cmd


@pytest.mark.parametrize("activity,aloud", [((), True), (("watching",), False)])
def test_no_talking_over_a_video(activity, aloud, monkeypatch):
    spoken = []
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True, speaker=lambda *a: spoken.append(a))
    scene = env("mpv")
    scene.activity = activity
    monkeypatch.setattr(context, "gather", lambda *a: scene)
    e.run_command({"fr": "plein écran"})
    assert bool(spoken) is aloud
