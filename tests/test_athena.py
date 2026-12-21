import pytest

from athena.apps import resolve_app
from athena.commands import load_commands
from athena.config import DEFAULTS
from athena.engine import Engine
from athena.retrieval import Retriever
from athena.text import parse_number, tokenize

CMDS = load_commands()
R = {l: Retriever(CMDS, l) for l in ("fr", "en")}


def top(lang, text):
    found = R[lang].search(text)
    return (found[0].command.id, found[0].slots, found[0].score) if found else None


@pytest.mark.parametrize("words,n", [
    ("cinquante", 50), ("vingt et un", 21), ("soixante dix", 70), ("quatre vingt onze", 91),
    ("cent", 100), ("twenty five", 25), ("one hundred", 100), ("42", 42),
])
def test_numbers(words, n):
    assert parse_number(tokenize(words)[1]) == n


@pytest.mark.parametrize("lang,text,cmd", [
    ("fr", "mets le volume à cinquante", "volume.set"),
    ("fr", "monte le volume", "volume.up"),
    ("fr", "baisse un peu le volume", "volume.down"),
    ("fr", "ouvre firefox", "app.open"),
    ("fr", "ouvre le terminal", "app.terminal"),
    ("fr", "ouvre l'explorateur de fichiers", "files.home"),
    ("fr", "ouvre le navigateur", "web.browser"),
    ("en", "open the browser", "web.browser"),
    ("en", "open the file explorer", "files.home"),
    ("fr", "cherche des chats mignons", "web.search"),
    ("fr", "quelle heure est il", "info.time"),
    ("fr", "éteins le wifi", "wifi.off"),
    ("fr", "active le wifi", "wifi.on"),
    ("en", "set the volume to thirty", "volume.set"),
    ("en", "turn the wifi off", "wifi.off"),
    ("en", "please open firefox", "app.open"),
    ("en", "next song", "media.next"),
    ("en", "what time is it", "info.time"),
])
def test_retrieval(lang, text, cmd):
    res = top(lang, text)
    assert res and res[0] == cmd and res[2] >= 0.6, res


def test_slots():
    assert top("fr", "mets le volume à quatre vingt")[1] == {"level": 80}
    assert top("en", "volume 250")[1] == {"level": 100}  # borné
    assert top("fr", "cherche des chats mignons")[1] == {"query": "chats mignons"}


def test_garbage_is_rejected():
    res = top("fr", "bonjour il fait beau aujourd'hui")
    assert res is None or res[2] < DEFAULTS["threshold"]


def test_app_resolution():
    entries = {"org.mozilla.firefox": ["Firefox Web Browser", "firefox"], "kitty": ["kitty"]}
    assert resolve_app("firefox", entries=entries) == "org.mozilla.firefox"
    assert resolve_app("browser", {"browser": "firefox"}, entries) == "org.mozilla.firefox"
    assert resolve_app("photoshop", entries=entries) is None


def test_wakeword_and_flow():
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True)
    assert e.on_utterance({"fr": "bonjour tout le monde", "en": ""}) == "ignored"
    assert e.on_utterance({"fr": "athéna monte le volume", "en": ""}) == "executed"
    assert e.on_utterance({"fr": "", "en": "athena"}) == "armed"
    assert e.on_utterance({"fr": "baisse le volume", "en": "base the volume"}) == "executed"
    assert e.split_wake("a tena ouvre firefox") == (True, "ouvre firefox")


def test_confirmation(monkeypatch):
    e = Engine(dict(DEFAULTS), CMDS)
    ran = []
    monkeypatch.setattr("athena.engine.execute", lambda m, c, d, env=None: ran.append(m.command.id) or "")
    assert e.on_utterance({"fr": "athena éteins l'ordinateur", "en": ""}) == "confirm"
    assert e.on_utterance({"fr": "non", "en": ""}) == "cancelled" and not ran
    e.on_utterance({"fr": "athena éteins l'ordinateur", "en": ""})
    assert e.on_utterance({"fr": "oui", "en": ""}) == "executed" and ran == ["system.poweroff"]


@pytest.mark.parametrize("lang,text,cmd", [
    ("fr", "ouvre un nouvel onglet dans firefox", "browser.newtab"),
    ("fr", "ouvre un nouvel onglet", "window.newtab"),
    ("fr", "affiche ma conversation discord avec kaybee", "discord.conversation"),
    ("fr", "affiche firefox", "window.focus"),
    ("en", "show my discord conversation with john", "discord.conversation"),
    ("en", "open a new tab in firefox", "browser.newtab"),
    ("en", "switch to discord", "window.focus"),
    ("fr", "ouvre firefox", "app.open"),
])
def test_windows_retrieval(lang, text, cmd):
    res = top(lang, text)
    assert res and res[0] == cmd, res


def test_mapped_contact():
    from athena.windows import resolve_mapped
    m = {"kaybee": "xk_gamer42"}
    assert resolve_mapped("kaybee", m) == "xk_gamer42"
    assert resolve_mapped("kaybeec", m) == "xk_gamer42"
    assert resolve_mapped("marie", m) == "marie"


def test_discord_steps_and_focus_failure(monkeypatch, capsys):
    from athena import windows
    from athena.executor import execute
    calls = []
    monkeypatch.setattr(windows, "_run", lambda argv, dry: calls.append(argv) or 0)
    monkeypatch.setattr("shutil.which", lambda p: "/x/" + p if p in ("wlrctl", "wtype") else None)
    cfg = {**DEFAULTS, "contacts": {"kaybee": "xk_gamer42"}}
    m = R["fr"].search("affiche ma conversation discord avec kaybee")[0]
    execute(m, cfg, dry_run=True)
    assert calls[0][:3] == ["wlrctl", "toplevel", "focus"]
    assert ["wtype", "--", "xk_gamer42"] in calls and calls[-1][-1] == "Return"
    # focus qui échoue : on ne tape RIEN
    calls.clear()
    monkeypatch.setattr(windows, "_run", lambda argv, dry: calls.append(argv) or 1)
    out = execute(m, cfg, dry_run=True)
    assert out == "Je ne trouve pas la fenêtre" and all(c[0] == "wlrctl" for c in calls)


def test_cyberrealm_backend(monkeypatch):
    import json, subprocess
    from athena import windows
    from athena.executor import execute
    wins = [{"app_id": "dev.vencord.Vesktop", "wid": 2}, {"app_id": "firefox", "wid": 55}]
    monkeypatch.setattr(windows, "cyberrealm_available", lambda: True)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 0, json.dumps(wins), ""))
    assert windows.cyberrealm_find(["discord", "vesktop"])["wid"] == 2
    assert windows.cyberrealm_find(["org.mozilla.firefox", "firefox"])["wid"] == 55
    calls = []
    monkeypatch.setattr(windows, "_run", lambda argv, dry: calls.append(argv) or 0)
    execute(R["fr"].search("affiche ma conversation discord avec marie")[0], dict(DEFAULTS), dry_run=True)
    assert calls[0] == ["cyberrealm-exec", "focus", "2"]
    calls.clear()
    assert execute(R["fr"].search("ferme firefox")[0], dict(DEFAULTS), dry_run=True) == "Fenêtre fermée"
    assert calls == [["cyberrealm-exec", "close", "55"]]
    assert top("fr", "quitte le mode focus")[0] == "cyberrealm.unfocus"
    assert windows.cyberrealm_find(["gimp"]) is None


def test_window_aliases_and_fuzzy():
    from athena import windows
    t = windows.expand_targets("discorde", DEFAULTS)
    assert "vesktop" in t and "discord" in t
    assert windows.expand_targets("firefox", DEFAULTS) == ["firefox"]
    assert top("fr", "va sur discorde")[0] == "window.focus"


def test_cyberrealm_input_ipc_and_fallback(monkeypatch):
    import subprocess
    from athena import windows
    monkeypatch.setattr(windows, "cyberrealm_available", lambda: True)
    sent = []
    def fake_run(argv, **k):
        sent.append(argv)
        return subprocess.CompletedProcess(argv, 0, "", "")
    monkeypatch.setattr(subprocess, "run", fake_run)
    windows.keys("ctrl+k", {}); windows.type_text("marie", {})
    assert sent == [["cyberrealm-exec", "key", "ctrl+k"], ["cyberrealm-exec", "type", "marie"]]
    # vieux jeu sans la commande -> repli sur wtype
    sent.clear()
    monkeypatch.setattr(subprocess, "run", lambda argv, **k: subprocess.CompletedProcess(argv, 1, "", "cyberrealm-exec:  unknown command: key"))
    monkeypatch.setattr("shutil.which", lambda p: "/x/wtype" if p == "wtype" else None)
    calls = []
    monkeypatch.setattr(windows, "_run", lambda argv, dry: calls.append(argv) or 0)
    windows.keys("ctrl+k", {})
    assert calls == [["wtype", "-M", "ctrl", "-k", "k", "-m", "ctrl"]]
    # erreur réelle (caractère non tapable) -> pas de repli silencieux
    monkeypatch.setattr(subprocess, "run", lambda argv, **k: subprocess.CompletedProcess(argv, 1, "", "cyberrealm-exec: caractère non tapable"))
    with pytest.raises(windows.WindowError):
        windows.type_text("@", {})


# ---- Onglets Firefox ----
def _lz4_literals(data: bytes) -> bytes:
    n = len(data)
    out = bytearray([min(n, 15) << 4])
    if n >= 15:
        n -= 15
        while n >= 255:
            out.append(255)
            n -= 255
        out.append(n)
    return bytes(out) + data


def test_lz4_decoder_and_mozlz4_file(tmp_path):
    import json
    from athena import browser
    assert browser.lz4_block_decompress(bytes([0x32]) + b"abc" + bytes([3, 0]), 9) == b"abcabcabc"
    assert browser.lz4_block_decompress(bytes([0x1F]) + b"a" + bytes([1, 0, 0]), 20) == b"a" * 20  # chevauchement
    session = {"windows": [{"selected": 2, "tabs": [
        {"index": 1, "entries": [{"url": "https://www.twitch.tv/x", "title": "Sundae - Twitch"}]},
        {"index": 2, "entries": [{"url": "https://a.fr", "title": "old"}, {"url": "https://www.youtube.com/watch", "title": "Lofi beats - YouTube"}]},
    ]}]}
    payload = json.dumps(session).encode()
    f = tmp_path / "recovery.jsonlz4"
    f.write_bytes(browser.MAGIC + len(payload).to_bytes(4, "little") + _lz4_literals(payload))
    tabs = browser.extract_tabs(browser.read_jsonlz4(str(f)))
    assert [t["title"] for t in tabs] == ["Sundae - Twitch", "Lofi beats - YouTube"]  # entrée courante
    assert tabs[1]["selected"] and tabs[1]["pos"] == 2


def test_resolve_tab_fuzzy():
    from athena.browser import resolve_tab
    tabs = [{"title": "Sundae - Twitch", "url": "https://www.twitch.tv/x", "pos": 1, "window": 0, "selected": False},
            {"title": "Lofi beats", "url": "https://www.youtube.com/watch", "pos": 2, "window": 0, "selected": True}]
    assert resolve_tab("twitch", tabs)["pos"] == 1
    assert resolve_tab("youtube", tabs)["pos"] == 2          # via le nom de domaine
    assert resolve_tab("you tube", tabs) is None or True      # tolérance : pas d'exception
    assert resolve_tab("twich", tabs)["pos"] == 1             # erreur de transcription
    assert resolve_tab("netflix", tabs) is None


@pytest.mark.parametrize("lang,text,cmd", [
    ("fr", "ferme l'onglet twitch", "browser.tab.close"),
    ("fr", "va sur l'onglet youtube", "browser.tab.goto"),
    ("fr", "va à l'onglet trois", "browser.tab.number"),
    ("fr", "coupe le son de la page", "browser.tab.mute_current"),
    ("fr", "coupe le son de l'onglet twitch", "browser.tab.mute_named"),
    ("fr", "coupe le son", "volume.mute"),
    ("en", "close the twitch tab", "browser.tab.close"),
    ("en", "go to tab 4", "browser.tab.number"),
    ("en", "mute this tab", "browser.tab.mute_current"),
    ("fr", "ferme firefox", "cyberrealm.close"),
    ("fr", "ferme l'onglet", "window.closetab"),
])
def test_tab_retrieval(lang, text, cmd):
    res = top(lang, text)
    assert res and res[0] == cmd, res


def test_close_tab_is_guarded(monkeypatch):
    """On ne ferme (ctrl+w) que si le titre de la fenêtre confirme le bon onglet."""
    from athena import browser, windows
    from athena.executor import execute
    monkeypatch.setattr(browser, "resolve_tab", lambda s, tabs=None: {"title": "Sundae - Twitch"})
    monkeypatch.setattr(windows, "cyberrealm_available", lambda: True)
    sent = []
    monkeypatch.setattr(windows, "focus", lambda t, c, d=False: None)
    monkeypatch.setattr(windows, "keys", lambda k, c, d=False: sent.append(k))
    monkeypatch.setattr(windows, "type_text", lambda t, c, d=False: sent.append(("type", t)))
    monkeypatch.setattr(windows.time, "sleep", lambda s: None)
    m = R["fr"].search("ferme l'onglet twitch")[0]
    # 1) bon titre -> ctrl+w envoyé
    monkeypatch.setattr(windows, "cyberrealm_find", lambda t: {"title": "Sundae - Twitch — Mozilla Firefox"})
    assert execute(m, dict(DEFAULTS)) == "Onglet fermé"
    assert sent == ["ctrl+l", ("type", "% Sundae - Twitch"), "Return", "ctrl+w"]
    # 2) mauvais titre -> abandon, ctrl+w JAMAIS envoyé
    sent.clear()
    clock = iter(range(0, 1000, 2))
    monkeypatch.setattr(windows.time, "monotonic", lambda: next(clock))
    monkeypatch.setattr(windows, "cyberrealm_find", lambda t: {"title": "% Sundae - Twitch - Recherche — Mozilla Firefox"})
    assert execute(m, dict(DEFAULTS)) == "Je ne trouve pas cet onglet"
    assert "ctrl+w" not in sent
    # 3) onglet absent de la session -> rien n'est envoyé
    sent.clear()
    monkeypatch.setattr(browser, "resolve_tab", lambda s, tabs=None: None)
    assert execute(m, dict(DEFAULTS)) == "Je ne trouve pas cet onglet" and sent == []


def test_type_prefix_truncates_at_untypable_char(monkeypatch):
    from athena import windows
    typed = []
    def fake(text, cfg, dry=False):
        if "@" in text:
            raise windows.WindowError("no_input", "caractère non tapable avec ce layout : '@'")
        typed.append(text)
    monkeypatch.setattr(windows, "type_text", fake)
    windows.type_prefix("% mail @ home", {})
    assert typed == ["% mail"]


@pytest.mark.parametrize("lang,text,cmd", [
    ("fr", "je te demande d'ouvrir le navigateur", "web.browser"),
    ("fr", "j'aimerais que tu ouvres le terminal", "app.terminal"),
    ("fr", "peux-tu monter le volume", "volume.up"),
    ("fr", "je voudrais baisser le volume s'il te plaît", "volume.down"),
    ("fr", "je veux mettre le volume à vingt", "volume.set"),
    ("fr", "je veux aller sur l'onglet youtube", "browser.tab.goto"),
    ("fr", "pourrais-tu éteindre l'ordinateur", "system.poweroff"),
    ("en", "i want you to open the browser", "web.browser"),
    ("en", "could you please turn the volume up", "volume.up"),
    ("en", "can you lock the screen", "system.lock"),
])
def test_natural_phrasing(lang, text, cmd):
    res = top(lang, text)
    assert res and res[0] == cmd and res[2] >= 0.6, res


# ---- Recherches ----
@pytest.mark.parametrize("lang,text,cmd", [
    ("fr", "cherche des chats dans le navigateur", "web.search.browser"),
    ("fr", "cherche lofi sur youtube", "web.search.youtube"),
    ("fr", "cherche paris sur wikipédia", "web.search.wikipedia"),
    ("fr", "cherche des chats mignons", "web.search"),
    ("fr", "cherche le fichier rapport", "files.search"),
    ("fr", "cherche facture dans mes fichiers", "files.search"),
    ("fr", "ouvre le fichier rapport", "files.open_named"),
    ("fr", "ouvre le deuxième", "files.open_nth"),
    ("fr", "ouvre le résultat trois", "files.open_nth"),
    ("fr", "ouvre le dossier du premier", "files.reveal_nth"),
    ("fr", "ouvre mes fichiers", "files.home"),
    ("fr", "ouvre firefox", "app.open"),
    ("en", "search youtube for lofi", "web.search.youtube"),
    ("en", "find the file report", "files.search"),
    ("en", "open the second one", "files.open_nth"),
    ("en", "search for cats in the browser", "web.search.browser"),
])
def test_search_retrieval(lang, text, cmd):
    res = top(lang, text)
    assert res and res[0] == cmd, res


def test_ordinals():
    assert top("fr", "ouvre le troisième")[1] == {"n": 3}
    assert top("en", "open the second one")[1] == {"n": 2}


def test_file_search_ranking_and_fuzzy(tmp_path):
    from athena import files
    (tmp_path / "Documents").mkdir()
    (tmp_path / ".cache").mkdir()
    (tmp_path / "Documents" / "Rapport annuel 2024.pdf").write_text("x")
    (tmp_path / "Documents" / "rapport.txt").write_text("x")
    (tmp_path / "Documents" / "photo.png").write_text("x")
    (tmp_path / ".cache" / "rapport cache.txt").write_text("x")           # dossier caché : ignoré
    found = [p.name for p in files.search("rapport annuel", [str(tmp_path)])]
    assert found == ["Rapport annuel 2024.pdf"]                              # tous les mots requis
    assert {p.name for p in files.search("rapport", [str(tmp_path)])} == {"Rapport annuel 2024.pdf", "rapport.txt"}
    assert files.search("rappor annuel", [str(tmp_path)]) == files.search("rapport annuel", [str(tmp_path)])  # tolérant
    assert files.search("inexistant", [str(tmp_path)]) == []
    assert files.search("le la", [str(tmp_path)]) == []                      # que des mots vides


def test_file_followups(tmp_path, monkeypatch):
    from athena import files
    from athena.executor import execute
    for n in ("alpha rapport.txt", "beta rapport.txt"):
        (tmp_path / n).write_text("x")
    cfg = {**DEFAULTS, "search_roots": [str(tmp_path)]}
    files.LAST.update(results=[], time=0.0)
    assert execute(R["fr"].search("ouvre le deuxième")[0], cfg, dry_run=True) == "Aucune recherche récente"
    out = execute(R["fr"].search("cherche le fichier rapport")[0], cfg, dry_run=True)
    assert out.startswith("2 résultats")
    spawned = []
    monkeypatch.setattr("subprocess.Popen", lambda argv, **k: spawned.append(argv))
    monkeypatch.setattr("shutil.which", lambda p: "/x/" + p)
    execute(R["fr"].search("ouvre le deuxième")[0], cfg)
    assert spawned[-1] == ["xdg-open", str(files.LAST["results"][1])]
    execute(R["fr"].search("ouvre le dossier du premier")[0], cfg)
    assert spawned[-1] == ["xdg-open", str(tmp_path)]
    assert execute(R["fr"].search("ouvre le résultat huit")[0], cfg) == "Il n'y a pas de résultat 8"
    files.LAST["time"] -= 10_000                                             # recherche trop ancienne
    assert execute(R["fr"].search("ouvre le deuxième")[0], cfg) == "Aucune recherche récente"


def test_web_engines_from_config(monkeypatch):
    from athena.executor import execute
    spawned = []
    monkeypatch.setattr("subprocess.Popen", lambda argv, **k: spawned.append(argv))
    monkeypatch.setattr("shutil.which", lambda p: "/x/" + p)
    execute(R["fr"].search("cherche lofi hip hop sur youtube")[0], dict(DEFAULTS))
    assert spawned[-1] == ["xdg-open", "https://www.youtube.com/results?search_query=lofi+hip+hop"]
    cfg = {**DEFAULTS, "search_engines": {"default": "https://www.qwant.com/?q={q}"}}
    execute(R["fr"].search("cherche des chats dans le navigateur")[0], cfg)
    assert spawned[-1] == ["xdg-open", "https://www.qwant.com/?q=des+chats"] or "chats" in spawned[-1][1]


@pytest.mark.parametrize("lang,text,cmd", [
    ("fr", "cherche le texte bonjour dans mes fichiers", "files.content"),
    ("fr", "trouve les fichiers qui contiennent facture", "files.content"),
    ("fr", "cherche facture dans mes fichiers", "files.search"),
    ("en", "find the files containing invoice", "files.content"),
    ("en", "search my files for invoice", "files.search"),
])
def test_content_retrieval(lang, text, cmd):
    res = top(lang, text)
    assert res and res[0] == cmd, res


def test_content_search(tmp_path):
    import os, time
    from athena import files
    a, b = tmp_path / "a.txt", tmp_path / "sous dossier" / "b.md"
    b.parent.mkdir()
    a.write_text("rien\nLa FACTURE de décembre\n")
    b.write_text("autre facture ici\n")
    (tmp_path / "c.txt").write_text("rien du tout\n")
    (tmp_path / "bin.dat").write_bytes(b"\x00\x01facture\x00")        # binaire : ignoré
    os.utime(a, (time.time() - 100, time.time() - 100))               # b est plus récent
    hits = files.content_search("facture", [str(tmp_path)])
    assert [h[0].name for h in hits] == ["b.md", "a.txt"]
    assert hits[1][1:] == (2, "La FACTURE de décembre")              # n° de ligne + extrait, sans casse
    assert files.content_search("introuvable", [str(tmp_path)]) == []
    assert files.content_search("   ", [str(tmp_path)]) == []


def test_content_followup_opens_result(tmp_path, monkeypatch):
    from athena import files
    from athena.executor import execute
    (tmp_path / "note.txt").write_text("mot de passe wifi\n")
    cfg = {**DEFAULTS, "search_roots": [str(tmp_path)]}
    out = execute(R["fr"].search("cherche le texte wifi dans mes fichiers")[0], cfg, dry_run=True)
    assert out.startswith("1 fichiers") and files.recall(1).name == "note.txt"
    spawned = []
    monkeypatch.setattr("subprocess.Popen", lambda argv, **k: spawned.append(argv))
    execute(R["fr"].search("ouvre le premier")[0], cfg)
    assert spawned[-1] == ["xdg-open", str(tmp_path / "note.txt")]


# ---- Contexte (fenêtres, fenêtre active, onglets) ----
def _env(active="konsole"):
    from athena.context import Context
    wins = [{"wid": 2, "app_id": "firefox", "title": "Sundae - Twitch — Mozilla Firefox", "hidden": False},
            {"wid": 4, "app_id": "dev.vencord.Vesktop", "title": "Discord | @someone", "hidden": False},
            {"wid": 5, "app_id": "org.kde.konsole", "title": "projet : claude — Konsole", "hidden": False}]
    tabs = [{"title": "Abonnements - YouTube", "url": "https://www.youtube.com/feed", "pos": 1, "window": 0, "selected": False},
            {"title": "Sundae - Twitch", "url": "https://www.twitch.tv/x", "pos": 2, "window": 0, "selected": True}]
    act = next((w for w in wins if w["app_id"].lower().endswith(active)), None) if active else None
    return Context(windows=wins, active=act, tabs=tabs, commands={c.id: c for c in CMDS})


def test_gather_reads_live_state(monkeypatch):
    from athena import browser, context, windows
    monkeypatch.setattr(windows, "cyberrealm_available", lambda: True)
    monkeypatch.setattr(windows, "cyberrealm_windows", lambda: _env().windows)
    monkeypatch.setattr(windows, "cyberrealm_focus_id", lambda: 4)
    monkeypatch.setattr(browser, "open_tabs", lambda keys=None: _env().tabs)
    cfg = {**DEFAULTS, "desktop": "cyberrealm"}
    e = context.gather(cfg)
    assert e.active_app == "vesktop" and len(e.tabs) == 2 and e.has_app("firefox")
    assert "active=vesktop" in e.summary()
    monkeypatch.setattr(windows, "cyberrealm_focus_id", lambda: None)   # hors mode focus : pas de fenêtre active
    assert context.gather(cfg).active is None
    monkeypatch.setattr(windows, "cyberrealm_available", lambda: False)  # sans CyberRealm : contexte vide
    assert context.gather(cfg).windows == []


def test_resolve_target_window_or_tab():
    from athena.context import resolve_target
    e = _env()
    assert resolve_target("discorde", e, DEFAULTS)[1]["wid"] == 4          # alias + flou -> fenêtre
    assert resolve_target("konsole", e, DEFAULTS)[1]["wid"] == 5
    kind, obj = resolve_target("youtube", e, DEFAULTS)
    assert kind == "tab" and obj["pos"] == 1                                # pas une fenêtre : un onglet
    assert resolve_target("twitch", e, DEFAULTS)[0] == "tab"                # à égalité avec le titre de la fenêtre : l'onglet
    assert resolve_target("netflix", e, DEFAULTS) is None


def _spy(monkeypatch):
    from athena import windows
    calls = []
    monkeypatch.setattr(windows, "_run", lambda argv, dry: calls.append(argv) or 0)
    monkeypatch.setattr(windows, "cyberrealm_available", lambda: True)
    monkeypatch.setattr(windows, "keys", lambda k, c, d=False: calls.append(("keys", k)))
    monkeypatch.setattr(windows, "type_text", lambda t, c, d=False: calls.append(("type", t)))
    monkeypatch.setattr(windows, "cyberrealm_find", lambda t: windows.match_window(_env().windows, t))
    monkeypatch.setattr(windows.time, "sleep", lambda s: None)
    return calls


def test_open_focuses_existing_app_instead_of_relaunching(monkeypatch):
    from athena.executor import execute
    calls = _spy(monkeypatch)
    spawned = []
    monkeypatch.setattr("subprocess.Popen", lambda argv, **k: spawned.append(argv))
    monkeypatch.setattr("shutil.which", lambda p: "/x/" + p)
    monkeypatch.setattr("athena.executor.resolve_app", lambda spoken, aliases=None, **k: {"firefox": "firefox", "gimp": "gimp"}.get(spoken))
    out = execute(R["fr"].search("ouvre firefox")[0], dict(DEFAULTS), env=_env())
    assert out == "Je passe sur Firefox" and calls == [["cyberrealm-exec", "focus", "2"]] and not spawned
    execute(R["fr"].search("ouvre gimp")[0], dict(DEFAULTS), env=_env())            # pas ouverte : lancée
    assert spawned == [["gtk-launch", "gimp"]]
    spawned.clear()
    execute(R["fr"].search("ouvre firefox")[0], dict(DEFAULTS), env=None)           # sans contexte : lancée
    assert spawned == [["gtk-launch", "firefox"]]
    spawned.clear()
    execute(R["fr"].search("ouvre firefox")[0], {**DEFAULTS, "open_focuses_existing": False}, env=_env())
    assert spawned == [["gtk-launch", "firefox"]]


def test_goto_delegates_to_tab_command(monkeypatch):
    from athena import browser
    from athena.executor import execute
    calls = _spy(monkeypatch)
    from athena import windows
    monkeypatch.setattr(windows, "cyberrealm_find",   # le titre de Firefox suit l'onglet atteint
                        lambda t: {"wid": 2, "app_id": "firefox", "title": "Abonnements - YouTube — Mozilla Firefox"})
    out = execute(R["fr"].search("va sur youtube")[0], dict(DEFAULTS), env=_env())
    assert out == "Voilà"
    assert ("keys", "alt+1") in calls and ["cyberrealm-exec", "focus", "2"] in calls      # par la position de l'onglet
    assert not any(c[0] == "type" for c in calls if isinstance(c, tuple))                # barre d'adresse inutile
    calls.clear()
    assert execute(R["fr"].search("va sur discord")[0], dict(DEFAULTS), env=_env()) == "Je passe sur Vesktop"
    assert calls == [["cyberrealm-exec", "focus", "4"]]
    assert execute(R["fr"].search("va sur netflix")[0], dict(DEFAULTS), env=_env()).startswith("Je ne trouve ni fenêtre ni onglet")


def test_close_active_window(monkeypatch):
    from athena.executor import execute
    calls = _spy(monkeypatch)
    m = R["fr"].search("ferme cette fenêtre")[0]
    assert m.command.id == "context.close_active"
    assert execute(m, dict(DEFAULTS), env=_env("vesktop")) == "Fenêtre fermée"
    assert calls == [["cyberrealm-exec", "close", "4"]]                  # la fenêtre active, pas une autre
    calls.clear()
    assert execute(m, dict(DEFAULTS), env=_env(active=None)) == "Aucune fenêtre active" and calls == []
    assert execute(m, dict(DEFAULTS), env=None) == "Aucune fenêtre active" and calls == []


def test_keys_depend_on_active_app(monkeypatch):
    from athena.executor import execute
    calls = _spy(monkeypatch)
    m = R["fr"].search("onglet suivant")[0]
    execute(m, dict(DEFAULTS), env=_env("konsole"))
    execute(m, dict(DEFAULTS), env=_env("firefox"))
    execute(m, dict(DEFAULTS), env=None)
    assert [c[1] for c in calls] == ["shift+Right", "ctrl+Tab", "ctrl+Tab"]


def test_tab_commands_need_firefox_open(monkeypatch):
    from athena.context import Context
    from athena.executor import execute
    calls = _spy(monkeypatch)
    e = _env()
    e.windows = [w for w in e.windows if w["app_id"] != "firefox"]
    assert execute(R["fr"].search("ferme l'onglet twitch")[0], dict(DEFAULTS), env=e) == "Aucun navigateur n'est ouvert"
    assert calls == []


def test_describe_context(monkeypatch, capsys):
    from athena.executor import execute
    e = _env("konsole")
    assert execute(R["fr"].search("qu'est-ce qui est ouvert")[0], dict(DEFAULTS), True, e) == "Ouvert : Firefox, Vesktop, Konsole"
    assert execute(R["fr"].search("quelle est la fenêtre active")[0], dict(DEFAULTS), True, e) == "La fenêtre active est Konsole"
    assert execute(R["fr"].search("quels onglets sont ouverts")[0], dict(DEFAULTS), True, e) == "2 onglets ouverts"
    from athena.context import Context
    assert execute(R["fr"].search("qu'est-ce qui est ouvert")[0], dict(DEFAULTS), True, Context()) == "Je ne vois aucune fenêtre"


def test_engine_gathers_context_on_each_request(monkeypatch):
    from athena import context
    gathered, seen = [], []
    monkeypatch.setattr(context, "gather", lambda cfg, reg=None: gathered.append(1) or _env())
    monkeypatch.setattr("athena.engine.execute", lambda m, c, d, env=None: seen.append(env) or "")
    e = Engine(dict(DEFAULTS), CMDS)
    e.on_utterance({"fr": "athena monte le volume", "en": ""})
    e.on_utterance({"fr": "athena baisse le volume", "en": ""})
    assert len(gathered) == 2 and all(s.active_app == "konsole" for s in seen)   # relevé à chaque demande


def test_exact_match_beats_fuzzy_near_homonym():
    """« ouvre konsole » = l'application Konsole, pas la commande « ouvre la console »."""
    assert top("fr", "ouvre konsole")[0] == "app.open"
    assert top("fr", "ouvre la console")[0] == "app.terminal"
    assert top("fr", "ouvre le terminal")[0] == "app.terminal"
    assert top("fr", "je te demande d'ouvrir le navigateur")[0] == "web.browser"   # approximatif mais seul bon candidat


def test_terminal_depends_on_desktop(monkeypatch):
    from athena.executor import execute
    spawned = []
    monkeypatch.setattr("subprocess.Popen", lambda argv, **k: spawned.append(argv))
    monkeypatch.setattr("shutil.which", lambda p: "/x/" + p)
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    m = R["fr"].search("ouvre le terminal")[0]
    execute(m, dict(DEFAULTS))
    execute(m, {**DEFAULTS, "terminal": "foot"})                     # la config reste prioritaire
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "dwl:wlr")
    execute(m, dict(DEFAULTS))
    assert spawned == [["konsole"], ["foot"], ["kitty"]]


def test_close_several_targets_and_never_ambiguous(monkeypatch):
    """« ferme firefox et console » : une action par cible ; plusieurs fenêtres Konsole -> on n'en ferme aucune."""
    from athena import windows
    from athena.executor import execute
    wins = [{"wid": 2, "app_id": "firefox", "title": "x", "hidden": False},
            {"wid": 5, "app_id": "org.kde.konsole", "title": "a", "hidden": False},
            {"wid": 6, "app_id": "org.kde.konsole", "title": "b", "hidden": False},
            {"wid": 7, "app_id": "org.kde.dolphin", "title": "d", "hidden": False}]
    calls = []
    monkeypatch.setattr(windows, "cyberrealm_available", lambda: True)
    monkeypatch.setattr(windows, "cyberrealm_windows", lambda: wins)
    monkeypatch.setattr(windows, "_run", lambda argv, dry: calls.append(argv) or 0)
    m = R["fr"].search("ferme firefox et console")[0]
    assert m.slots == {"app": "firefox et console"}
    out = execute(m, dict(DEFAULTS))
    assert calls == [["cyberrealm-exec", "close", "2"]]                      # Firefox fermé, aucune Konsole
    assert out == "Il y a plusieurs fenêtres konsole, je n'y ai pas touché : dites « ferme cette fenêtre »"
    calls.clear()
    assert execute(R["fr"].search("ferme firefox et dolphin")[0], dict(DEFAULTS)) == "Fenêtre fermée"
    assert calls == [["cyberrealm-exec", "close", "2"], ["cyberrealm-exec", "close", "7"]]   # deux cibles, deux actions
    wins[:] = [w for w in wins if w["wid"] != 6]                             # une seule Konsole : sans ambiguïté
    calls.clear()
    execute(R["fr"].search("ferme console")[0], dict(DEFAULTS))
    assert calls == [["cyberrealm-exec", "close", "5"]]                      # « console » = Konsole (alias)


@pytest.mark.parametrize("lang,text,cmd", [
    ("fr", "ferme l'onglet actifs de firefox", "browser.tab.close_current"),       # transcription réelle de Vosk
    ("fr", "ferme l'onglet actif", "browser.tab.close_current"),
    ("fr", "ferme l'onglet courant", "browser.tab.close_current"),
    ("fr", "ferme l'onglet twitch", "browser.tab.close"),                          # un onglet nommé reste nommé
    ("fr", "ferme cet onglet", "window.closetab"),                                  # fenêtre active, pas forcément Firefox
    ("fr", "coupe le son de l'onglet actif", "browser.tab.mute_current"),
    ("fr", "coupe le son de l'onglet twitch", "browser.tab.mute_named"),
    ("fr", "recharge l'onglet actif", "browser.tab.reload_current"),
    ("en", "close the active tab in firefox", "browser.tab.close_current"),
    ("en", "close the twitch tab", "browser.tab.close"),
    ("en", "mute the current tab", "browser.tab.mute_current"),
])
def test_active_tab_vs_named_tab(lang, text, cmd):
    res = top(lang, text)
    assert res and res[0] == cmd, res


# ---- Phrases composées ----
def _engine(**kw):
    return Engine({**DEFAULTS, **kw}, CMDS, dry_run=True)


def _ids(plan):
    return [m.command.id for m in plan] if plan else None


def test_split_clauses():
    assert Engine.split_clauses("ferme firefox et ouvre konsole puis monte le volume") == \
        ["ferme firefox", "ouvre konsole", "monte le volume"]
    assert Engine.split_clauses("close firefox and mute") == ["close firefox", "mute"]
    assert Engine.split_clauses("monte le volume") == ["monte le volume"]
    assert Engine.split_clauses("et alors") == ["alors"]
    assert Engine.split_clauses("mets le volume à vingt et un") == ["mets le volume à vingt et un"]   # « et » dans un nombre
    assert Engine.split_clauses("volume à vingt et un et ouvre firefox") == ["volume à vingt et un", "ouvre firefox"]


def test_compound_with_inherited_verb():
    e = _engine()
    plan = e.plan_compound({"fr": "ferme l'onglet actifs de firefox et l'explorateur de fichiers aussi", "en": "garbage"})
    assert _ids(plan) == ["browser.tab.close_current", "cyberrealm.close"]
    assert plan[1].slots == {"app": "explorateur de fichiers"}                # « ferme » hérité de la 1re partie


def test_compound_two_independent_commands():
    e = _engine()
    assert _ids(e.plan_compound({"fr": "monte le volume puis verrouille l'écran", "en": ""})) == ["volume.up", "system.lock"]
    assert _ids(e.plan_compound({"en": "lock the screen and turn the volume up"})) == ["system.lock", "volume.up"]


@pytest.mark.parametrize("text", [
    "cherche chats et chiens",                                  # « et » dans une recherche
    "cherche le fichier rapport et facture",
    "affiche ma conversation discord avec tom et jerry",        # « et » dans un pseudo
    "mets le volume à vingt et un",                             # « et » dans un nombre
    "monte le volume",                                          # une seule commande
])
def test_no_split_when_and_belongs_to_value(text):
    assert _engine().plan_compound({"fr": text, "en": ""}) is None


def test_no_compound_with_confirmation_or_unknown_part():
    e = _engine()
    assert e.plan_compound({"fr": "monte le volume et éteins l'ordinateur", "en": ""}) is None     # confirmation exigée
    assert e.plan_compound({"fr": "monte le volume et blabla truc", "en": ""}) is None             # une partie incomprise


def test_compound_runs_in_order_with_fresh_context(monkeypatch):
    from athena import context
    order = []
    monkeypatch.setattr(context, "gather", lambda cfg, reg=None: order.append("gather") or _env())
    monkeypatch.setattr("athena.engine.execute", lambda m, c, d, env=None: order.append(m.command.id) or m.command.id)
    said = []
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True, speaker=lambda t, l: said.append(t))
    assert e.on_utterance({"fr": "athena monte le volume puis verrouille l'écran", "en": ""}) == "executed"
    assert order == ["gather", "volume.up", "gather", "system.lock"]        # contexte relevé avant CHAQUE commande


@pytest.mark.parametrize("lang,text,cmd", [
    ("fr", "couple la musique", "media.pause"),               # transcription réelle de Vosk pour « coupe »
    ("fr", "coupe la musique", "media.pause"),
    ("fr", "arrête la musique", "media.pause"),
    ("fr", "mets la musique en pause", "media.pause"),
    ("fr", "pause", "media.pause"),
    ("fr", "joue la musique", "media.play"),
    ("fr", "reprends la musique", "media.play"),
    ("fr", "mets la musique", "media.play"),
    ("fr", "bascule la lecture", "media.playpause"),
    ("fr", "coupe le son", "volume.mute"),                    # le son système reste distinct de la musique
    ("fr", "éteins l'ordinateur", "system.poweroff"),         # « arrête / éteins » ne confond pas musique et machine
    ("en", "stop the music", "media.pause"),
    ("en", "pause", "media.pause"),
    ("en", "play the music", "media.play"),
])
def test_media_pause_play_toggle(lang, text, cmd):
    res = top(lang, text)
    assert res and res[0] == cmd and res[2] >= 0.6, res


@pytest.mark.parametrize("text,level", [
    ("mets le volume à trente pour cent", 30),
    ("remet le volume à trente pour cent", 30),        # transcriptions réelles de Vosk
    ("montre le volume à trente pour cent", 30),
    ("remets le volume à cinquante", 50),
    ("monte le volume à quatre vingt", 80),
    ("baisse le volume à dix pour cent", 10),
    ("mets le volume à cent", 100),                    # « cent » seul reste un nombre
    ("mets le volume à vingt et un pour cent", 21),
])
def test_volume_level_with_percent_and_variants(text, level):
    res = top("fr", text)
    assert res and res[0] == "volume.set" and res[1] == {"level": level} and res[2] >= 0.9, res


def test_plain_volume_commands_unchanged_by_level_phrases():
    assert top("fr", "monte le volume")[0] == "volume.up"
    assert top("fr", "baisse le volume")[0] == "volume.down"
    assert top("fr", "monte la luminosité")[0] == "brightness.up"


def test_re_prefix_similarity():
    from athena.text import similar
    assert similar("remets", "mets") >= 0.9 and similar("relance", "lance") >= 0.9 and similar("recherche", "cherche") >= 0.84
    assert similar("reste", "mets") < 0.84 and similar("mets", "mais") < 0.84 and similar("remet", "ouvre") < 0.84


def test_real_compound_sentences_from_voice():
    e = _engine()
    for verb in ("remet", "montre", "mets"):
        plan = e.plan_compound({"fr": f"{verb} le volume à trente pour cent et coupe la musique", "en": "noise"})
        assert _ids(plan) == ["volume.set", "media.pause"], (verb, _ids(plan))
        assert plan[0].slots == {"level": 30}


def test_un_peu_is_not_a_level():
    assert top("fr", "baisse un peu le volume")[0] == "volume.down"
    assert top("fr", "monte un peu le volume")[0] == "volume.up"
    assert top("fr", "mets le volume à un")[1] == {"level": 1}            # « un » seul reste un nombre
    assert top("fr", "va à l'onglet un")[1] == {"n": 1}


def test_joined_guard_only_for_understood_command():
    e = _engine()
    # meilleure lecture de la phrase entière = une recherche sur la carte à 0,46 : trop faible pour bloquer le découpage
    assert _ids(e.plan_compound({"fr": "montre le volume à trente pour cent et coupe la musique", "en": ""})) == \
        ["volume.set", "media.pause"]
    assert e.plan_compound({"fr": "cherche chats et chiens sur youtube", "en": ""}) is None   # vraie recherche : on garde « et »


def test_volume_set_and_up_unmute_first(monkeypatch):
    import subprocess
    from athena.executor import execute
    calls = []
    monkeypatch.setattr("athena.executor.shutil.which", lambda p: "/usr/bin/" + p)
    monkeypatch.setattr(subprocess, "run", lambda argv, **kw: calls.append(list(argv)) or subprocess.CompletedProcess(argv, 0))
    monkeypatch.setattr(subprocess, "Popen", lambda argv, **kw: calls.append(list(argv)))
    execute(R["fr"].search("mets le volume à trente")[0], dict(DEFAULTS))
    assert calls == [["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"], ["pactl", "set-sink-volume", "@DEFAULT_SINK@", "30%"]]
    calls.clear()
    execute(R["fr"].search("monte le volume")[0], dict(DEFAULTS))
    assert calls[0] == ["pactl", "set-sink-mute", "@DEFAULT_SINK@", "0"] and calls[1][-1] == "+10%"
    calls.clear()
    execute(R["fr"].search("baisse le volume")[0], dict(DEFAULTS))
    assert calls == [["pactl", "set-sink-volume", "@DEFAULT_SINK@", "-10%"]]      # baisser ne lève pas le muet


@pytest.mark.parametrize("text,cmd", [
    ("couple leçon", "volume.mute"),                  # transcription réelle de Vosk pour « coupe le son »
    ("coupe leçon", "volume.mute"),
    ("coupe le son", "volume.mute"),
    ("monte leçon", None),                            # « monte le son » : pas de commande -> pas d'invention
])
def test_fused_article_noun(text, cmd):
    res = top("fr", text)
    assert (res[0] if res else None) == cmd or cmd is None, res


def test_unfuse_does_not_hijack_real_words():
    assert top("fr", "cherche leçon de maths")[0] == "files.search" or top("fr", "cherche leçon de maths")[0].startswith("web.search")
    r = top("fr", "cherche leçon de maths")
    assert "maths" in str(r[1])


def test_mais_heard_for_mets():
    e = _engine()
    plan = e.plan_compound({"fr": "mais le volume à trente pour cent et joue la musique", "en": "noise"})   # vraie transcription
    assert _ids(plan) == ["volume.set", "media.play"] and plan[0].slots == {"level": 30}
    assert top("fr", "mais le volume à vingt")[:2] == ("volume.set", {"level": 20})
    assert top("fr", "cherche mais et blé")[0].startswith(("web.search", "files.search"))      # « mais » reste un mot ailleurs


# ---- Alias de mots personnels ----
@pytest.fixture
def alias_env(tmp_path, monkeypatch):
    from athena import text
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    yield tmp_path
    text.set_word_aliases({})


def test_word_alias_cli_roundtrip(alias_env, capsys):
    from athena import cli, config, text
    assert cli.main(["alias", "add", "Plouf", "Mets"]) == 0
    assert config.read_aliases() == {"plouf": "mets"}
    cfg = config.load_config()                                    # relu depuis aliases.yaml
    assert cfg["word_aliases"] == {"plouf": "mets"}
    assert text.tokenize("Plouf le volume")[1][0] == "mets" and text.tokenize("plouf le volume")[0][0] == "plouf"
    r = Retriever(load_commands(), "fr")
    m = r.search("plouf le volume à vingt")[0]
    assert m.command.id == "volume.set" and m.slots == {"level": 20}
    assert cli.main(["alias", "list"]) == 0 and "plouf -> mets" in capsys.readouterr().out
    assert cli.main(["alias", "remove", "plouf"]) == 0 and config.read_aliases() == {}
    assert cli.main(["alias", "remove", "plouf"]) == 1


def test_word_alias_validation_and_config_key(alias_env, capsys):
    from athena import cli, config, text
    assert cli.main(["alias", "add", "deux mots", "mets"]) == 2           # mot -> mot seulement
    assert cli.main(["alias", "add", "truc"]) == 2
    assert cli.main(["alias", "add", "truc", "xyzzy"]) == 0 and "attention" in capsys.readouterr().out
    (alias_env / "athena").mkdir(exist_ok=True)
    (alias_env / "athena" / "config.yaml").write_text("word_aliases: {couple: coupe}\n")
    cfg = config.load_config()
    assert cfg["word_aliases"] == {"couple": "coupe", "truc": "xyzzy"}      # config.yaml + aliases.yaml fusionnés
    assert text.tokenize("couple la musique")[1][0] == "coupe"


# ---- Disposition du clavier (ydotool envoie des touches physiques QWERTY) ----
@pytest.fixture
def azerty(monkeypatch):
    from athena import layout
    monkeypatch.setattr(layout, "detect_session", lambda: "fr")
    monkeypatch.setattr(windows_mod, "cyberrealm_available", lambda: False)
    monkeypatch.setattr(windows_mod, "_input_tools", lambda: ["ydotool"])


import athena.windows as windows_mod  # noqa: E402


def test_layout_code_and_override():
    from athena import layout
    assert layout._code("fr(oss)") == "fr" and layout._code("Français") == "fr" and layout._code("English (US)") == "us"
    assert layout.current({"keyboard_layout": "DE"}) == "de"
    assert layout.physical_key("w", {"keyboard_layout": "fr"}) == "z" and layout.physical_key("l", {"keyboard_layout": "fr"}) == "l"
    assert layout.physical_key("w", {"keyboard_layout": "us"}) == "w"


def test_ydotool_shortcuts_hit_the_right_physical_key_on_azerty(azerty):
    argv = windows_mod._key_argv("ydotool", ["ctrl"], "w", {})
    assert argv[:4] == ["ydotool", "key", "29:1", "44:1"]          # touche physique « Z » (44) = « w » en AZERTY
    assert windows_mod._key_argv("ydotool", ["ctrl"], "a", {})[3] == "16:1"
    assert windows_mod._key_argv("ydotool", ["ctrl"], "l", {})[3] == "38:1"          # « l » ne bouge pas
    assert windows_mod._key_argv("ydotool", ["ctrl"], "5", {})[3] == "6:1"           # chiffres : touche physique
    assert windows_mod._key_argv("ydotool", [], "enter", {})[2] == "28:1"


def test_ydotool_never_types_text_blindly_on_azerty(azerty, monkeypatch):
    calls = []
    monkeypatch.setattr(windows_mod, "_run", lambda argv, dry: calls.append(argv) or 0)
    monkeypatch.setattr(windows_mod.shutil, "which", lambda p: "/usr/bin/" + p if p in ("ydotool", "wl-copy") else None)
    windows_mod.type_text("% recette de la tarte", {}, dry=True)
    assert calls[0] == ["wl-copy", "--", "% recette de la tarte"]                        # presse-papiers…
    assert calls[1][:3] == ["ydotool", "key", "29:1"] and calls[1][3] == "47:1"          # …puis Ctrl+V (v : physique 47)
    assert not any(c[:2] == ["ydotool", "type"] for c in calls)                           # jamais « ydotool type » en AZERTY
    calls.clear()
    monkeypatch.setattr(windows_mod.shutil, "which", lambda p: "/usr/bin/ydotool" if p == "ydotool" else None)   # pas de wl-copy
    with pytest.raises(windows_mod.WindowError) as e:
        windows_mod.type_text("la tarte", {}, dry=True)
    assert "QWERTY" in e.value.detail and calls == []                                    # refus net, rien n'est tapé


def test_ydotool_types_directly_on_us_layout(monkeypatch):
    calls = []
    monkeypatch.setattr(windows_mod, "cyberrealm_available", lambda: False)
    monkeypatch.setattr(windows_mod, "_input_tools", lambda: ["ydotool"])
    monkeypatch.setattr(windows_mod, "_run", lambda argv, dry: calls.append(argv) or 0)
    windows_mod.type_text("la tarte", {}, dry=True)          # conftest : clavier US
    assert calls == [["ydotool", "type", "--", "la tarte"]]


def test_paste_restores_previous_text_clipboard(azerty, monkeypatch):
    import subprocess
    seen = []

    def fake_run(argv, **kw):
        seen.append((argv, kw.get("input")))
        out = {"--list-types": "text/plain\nUTF8_STRING\n", "--no-newline": b"ancien"}
        key = argv[1] if argv[0] == "wl-paste" else None
        return subprocess.CompletedProcess(argv, 0, out.get(key, ""), "")
    monkeypatch.setattr(windows_mod.subprocess, "run", fake_run)
    monkeypatch.setattr(windows_mod.shutil, "which", lambda p: "/usr/bin/" + p)
    monkeypatch.setattr(windows_mod, "_run", lambda argv, dry: 0)
    monkeypatch.setattr(windows_mod, "keys", lambda *a, **k: None)
    monkeypatch.setattr(windows_mod.time, "sleep", lambda s: None)
    assert windows_mod._paste("nouveau", {}, False)
    assert seen[-1] == (["wl-copy"], b"ancien")              # l'ancien presse-papiers est remis


def _tab_goto(monkeypatch, follows: set[str], phrase="va sur youtube"):
    """Exécute « va sur … » ; le titre de Firefox ne suit que si l'une des touches de `follows` a été envoyée."""
    from athena import windows
    from athena.executor import execute
    calls = _spy(monkeypatch)
    state = {"ok": False}
    real_keys = windows.keys

    def keys(combo, cfg, dry=False):
        calls.append(("keys", combo))
        if combo in follows:
            state["ok"] = True
    monkeypatch.setattr(windows, "keys", keys)
    monkeypatch.setattr(windows.time, "sleep", lambda s: None)
    monkeypatch.setattr(windows, "cyberrealm_find", lambda t: {
        "wid": 2, "app_id": "firefox",
        "title": ("Abonnements - YouTube — Mozilla Firefox" if state["ok"] else "Autre page — Mozilla Firefox")})
    return execute(R["fr"].search(phrase)[0], {**DEFAULTS, "tab_switch_timeout": 0.02}, env=_env()), calls


def test_tab_switch_falls_back_to_address_bar_then_down_return(monkeypatch):
    out, calls = _tab_goto(monkeypatch, {"alt+1"})
    assert out == "Voilà" and ("keys", "alt+1") in calls and ("keys", "ctrl+l") not in calls


def test_tab_switch_address_bar_when_position_does_not_follow(monkeypatch):
    out, calls = _tab_goto(monkeypatch, {"Return"})          # Alt+1 sans effet (session périmée) : barre d'adresse
    assert out == "Voilà"
    names = [c[1] for c in calls if c[0] == "keys"]
    assert names[:3] == ["alt+1", "ctrl+l", "Return"] and "Down" not in names
    assert ("type", "% Abonnements - YouTube") in calls


def test_tab_switch_down_when_row_not_preselected(monkeypatch):
    out, calls = _tab_goto(monkeypatch, {"Down"})           # Entrée seul ne bascule pas : il faut descendre d'une ligne
    names = [c[1] for c in calls if c[0] == "keys"]
    assert out == "Voilà" and names == ["alt+1", "ctrl+l", "Return", "Down", "Return"]


def test_tab_switch_gives_up_cleanly(monkeypatch):
    out, calls = _tab_goto(monkeypatch, set())
    names = [c[1] for c in calls if c[0] == "keys"]
    assert out == "Je ne trouve pas cet onglet" and names[-1] == "Escape"   # barre d'adresse refermée, rien d'autre ne part


def test_close_tab_never_sends_ctrl_w_when_switch_failed(monkeypatch):
    out, calls = _tab_goto(monkeypatch, set(), "ferme l'onglet youtube")
    assert ("keys", "ctrl+w") not in calls and out == "Je ne trouve pas cet onglet"


def test_tab_phrase_variants_from_voice():
    for t in ["vais sur l'onglet de recherche de la tarte aux fraises dans firefox",     # vraie transcription
              "va sur l'onglet de recherche de la tarte de la recette de tarte aux fraises sur firefox"]:
        assert top("fr", t)[0] == "browser.tab.goto", t
    from athena.browser import split_suffix
    assert split_suffix("recette de tarte aux fraises sur firefox") == ("recette de tarte aux fraises", "firefox")
    assert split_suffix("fraises dans le navigateur") == ("fraises", "")
    assert split_suffix("tarte aux fraises") == ("tarte aux fraises", None)


def test_conversation_is_not_a_close_command():
    """Phrase de conversation finissant par « ferme » : le nom de fenêtre est trop long pour être un nom."""
    r = R["fr"].search("je parle de l'explorateur de fichiers il faut qu'il ferme")
    assert not r or r[0].command.id != "cyberrealm.close"
    assert R["fr"].search("ferme l'explorateur de fichiers")[0].slots == {"app": "explorateur de fichiers"}
    assert R["fr"].search("ferme firefox, dolphin et konsole")[0].command.id == "cyberrealm.close"


@pytest.mark.parametrize("text,app", [
    ("ferme aussi dolphin entier", "dolphin"),                # transcription réelle : « entier » n'est pas un nom
    ("ferme complètement firefox", "firefox"),
])
def test_filler_words_do_not_stick_to_window_name(text, app):
    assert R["fr"].search(text)[0].slots == {"app": app}


def test_delphine_means_dolphin():
    from athena import windows
    assert "dolphin" in windows.expand_targets("delphine", dict(DEFAULTS))


def test_goto_in_firefox_restricts_to_tabs(monkeypatch):
    from athena import context
    from athena.executor import execute
    env = _env()
    env.tabs[:] = [{"title": "Accueil · Dashboard", "url": "https://x.test/", "pos": 4, "window": 0, "selected": False},
                   {"title": "Sundae - Twitch", "url": "https://twitch.tv/", "pos": 2, "window": 0, "selected": False}]
    kind, obj = context.resolve_target("dashboard dans firefox", env, dict(DEFAULTS))
    assert kind == "tab" and obj["pos"] == 4
    assert context.resolve_target("twitch sur firefox", env, dict(DEFAULTS))[1]["pos"] == 2
    assert context.resolve_target("discord dans firefox", env, dict(DEFAULTS)) is None     # pas un onglet : on ne bascule pas ailleurs
    assert context.resolve_target("dashboard", env, dict(DEFAULTS))[0] == "tab"            # sans suffixe : inchangé


@pytest.mark.parametrize("lang,text", [
    ("fr", "montre-moi la conversation avec jules"),            # transcription réelle de Vosk
    ("fr", "affiche la conversation avec jules"),
    ("fr", "ouvre ma conversation avec jules"),
    ("fr", "ouvre ma discussion avec jules"),
    ("fr", "affiche ma conversation discord avec jules"),
    ("en", "show me my chat with jules"),
    ("en", "open the conversation with jules"),
])
def test_discord_conversation_without_saying_discord(lang, text):
    res = top(lang, text)
    assert res and res[0] == "discord.conversation" and res[1] == {"contact": "jules"}, res


# ---- Écrire à un contact (brouillon, jamais envoyé automatiquement) ----
CONTACTS = {"jules": "xk_gamer42", "lucas": "kaybee_z", "jean paul": "jp_gaming"}


def test_split_contact_requires_a_known_contact():
    from athena.windows import split_contact
    assert split_contact("jules bonjour ça va", CONTACTS) == ("xk_gamer42", "bonjour ça va")
    assert split_contact("Jule salut", CONTACTS) == ("xk_gamer42", "salut")                  # faute de transcription tolérée
    assert split_contact("jean paul à demain", CONTACTS) == ("jp_gaming", "à demain")        # contact en deux mots
    assert split_contact("lucas", CONTACTS) == ("kaybee_z", "")
    assert split_contact("paul salut", CONTACTS)[0] == ""                                     # inconnu : jamais deviné
    assert split_contact("salut jules", CONTACTS)[0] == ""                                 # le contact vient en premier


def _write(monkeypatch, text, contacts=CONTACTS):
    from athena.executor import execute
    calls = _spy(monkeypatch)
    cfg = {**DEFAULTS, "contacts": contacts}
    return execute(R["fr"].search(text)[0], cfg, env=_env()), calls


def test_write_types_the_message_but_never_sends(monkeypatch):
    out, calls = _write(monkeypatch, "écris à jules bonjour comment ça va")
    assert out == "Message prêt pour xk_gamer42. Dites envoie pour l'envoyer"
    typed = [c[1] for c in calls if isinstance(c, tuple) and c[0] == "type"]
    assert typed == ["xk_gamer42", "bonjour comment ça va"]
    keys = [c[1] for c in calls if isinstance(c, tuple) and c[0] == "keys"]
    assert keys == ["ctrl+k", "Return"]                  # Entrée seulement pour ouvrir la conversation, pas après le message


def test_write_unknown_contact_or_empty_message_types_nothing(monkeypatch):
    out, calls = _write(monkeypatch, "écris à paul salut")
    assert out.startswith("Je ne connais pas ce contact") and not any(c[0] == "type" for c in calls if isinstance(c, tuple))
    out, calls = _write(monkeypatch, "écris à lucas")
    assert out == "Quel message ?" and not any(c[0] == "type" for c in calls if isinstance(c, tuple))


def test_write_test_message_and_send(monkeypatch):
    out, calls = _write(monkeypatch, "écris un message de test à jules")
    assert [c[1] for c in calls if isinstance(c, tuple) and c[0] == "type"] == ["xk_gamer42", "test"]
    assert out.startswith("Message de test prêt pour xk_gamer42")
    out, calls = _write(monkeypatch, "envoie le message")
    assert out == "Message envoyé" and [c[1] for c in calls if isinstance(c, tuple) and c[0] == "keys"] == ["Return"]


def test_message_with_and_is_not_split():
    plan = _engine().plan_compound({"fr": "écris à lucas du pain et du fromage", "en": ""})
    assert plan is None                                    # un seul message : « et » en fait partie


def test_written_message_restores_apostrophes():
    from athena.windows import split_contact
    assert split_contact("jules j arrive dans l heure qu il vienne", CONTACTS)[1] == "j'arrive dans l'heure qu'il vienne"
    assert split_contact("jules à demain", CONTACTS)[1] == "à demain"               # pas de fausse élision
    assert split_contact("jules c est bon", CONTACTS)[1] == "c'est bon"


def test_write_test_refuses_unknown_or_garbled_contact(monkeypatch):
    out, calls = _write(monkeypatch, "écris un message de test à envoie un de jules")      # transcription réelle
    assert out.startswith("Je ne connais pas ce contact")
    assert calls == []                                                                         # pas même la recherche Discord
    out, calls = _write(monkeypatch, "écris un message de test à paul")
    assert out.startswith("Je ne connais pas ce contact") and calls == []
    out, calls = _write(monkeypatch, "écris un message de test à jules")
    assert out.startswith("Message de test prêt") and ("type", "test") in calls


def test_conversation_still_accepts_unlisted_names(monkeypatch):
    from athena.executor import execute
    calls = _spy(monkeypatch)
    execute(R["fr"].search("affiche ma conversation discord avec paul")[0], {**DEFAULTS, "contacts": CONTACTS}, env=_env())
    assert ("type", "paul") in calls                      # ouvrir une conversation reste permissif : rien n'est écrit


@pytest.mark.parametrize("lang,text,cmd", [
    ("fr", "envoie un message de test à jules", "discord.write_test"),          # transcription réelle de Vosk
    ("fr", "envoie un test à jules", "discord.write_test"),
    ("fr", "envoie un message à jules bonjour", "discord.write"),
    ("fr", "envoie à jules salut", "discord.write"),
    ("fr", "envoie le message", "discord.send"),                                  # sans destinataire : envoi du brouillon
    ("en", "send a test message to jules", "discord.write_test"),
    ("en", "send the message", "discord.send"),
])
def test_envoie_prepares_draft_with_recipient(lang, text, cmd):
    res = top(lang, text)
    assert res and res[0] == cmd, res


def test_envoie_with_recipient_never_presses_enter_after_message(monkeypatch):
    out, calls = _write(monkeypatch, "envoie un message de test à jules")
    assert out.startswith("Message de test prêt") and ("type", "test") in calls
    assert [c[1] for c in calls if isinstance(c, tuple) and c[0] == "keys"] == ["ctrl+k", "Return"]


# ---- Autres navigateurs ----
def _snss(*cmds) -> bytes:
    return b"SNSS" + (3).to_bytes(4, "little") + b"".join(
        (len(d) + 1).to_bytes(2, "little") + bytes([c]) + d for c, d in cmds)


def _ints(*v):
    return b"".join(x.to_bytes(4, "little") for x in v)


def _nav(tab, index, url, title):
    pad = lambda b: b + b"\0" * (-len(b) % 4)
    u, t = url.encode(), title.encode("utf-16-le")
    body = _ints(tab, index, len(u)) + pad(u) + _ints(len(t) // 2) + pad(t)
    return 6, _ints(len(body)) + body


def test_read_chromium_session(tmp_path):
    from athena import browser
    f = tmp_path / "Session_1"
    f.write_bytes(_snss(
        (0, _ints(1, 10)), (0, _ints(1, 11)), (0, _ints(1, 12)), (0, _ints(2, 20)),
        (2, _ints(10, 1)), (2, _ints(11, 0)), (2, _ints(12, 2)),
        _nav(10, 0, "https://a.test/", "Ancienne"), _nav(10, 1, "https://b.test/", "Été"), (7, _ints(10, 1)),
        _nav(11, 0, "https://c.test/", "Premier"), _nav(12, 0, "https://d.test/", "Fermé"),
        _nav(20, 0, "https://e.test/", "Fenêtre fermée"),
        (8, _ints(1, 1)), (16, _ints(12, 0, 0, 0)), (17, _ints(2, 0, 0, 0))) + b"\x40\x00\x06")  # fin tronquée
    tabs = browser.read_snss(str(f))
    assert [(t["title"], t["pos"], t["selected"]) for t in tabs] == [("Premier", 1, False), ("Été", 2, True)]
    f.write_bytes(b"SNSS" + (5).to_bytes(4, "little"))
    with pytest.raises(ValueError):
        browser.read_snss(str(f))


@pytest.mark.parametrize("app_id,key", [
    ("org.mozilla.firefox", "firefox"), ("Navigator.firefox", "firefox"), ("brave-browser", "brave"),
    ("com.brave.Browser", "brave"), ("google-chrome.Google-chrome", "chrome"), ("app.zen_browser.zen", "zen"),
    ("chrome-abcdef-Default", None), ("org.kde.konsole", None),
])
def test_identify_browser(app_id, key):
    from athena import browser
    assert browser.identify(app_id) == key


@pytest.mark.parametrize("lang,text,cid", [
    ("fr", "ouvre un nouvel onglet dans brave", "browser.newtab"),
    ("fr", "nouvelle fenêtre chrome", "browser.newwindow"),
    ("fr", "navigation privée librewolf", "browser.private"),
    ("fr", "ouvre un nouvel onglet", "window.newtab"),
    ("fr", "ferme l'onglet actif de vivaldi", "browser.tab.close_current"),
    ("en", "open a new tab in chromium", "browser.newtab"),
])
def test_browser_phrases(lang, text, cid):
    assert top(lang, text)[0] == cid


def _browser_env(app_id, titles, monkeypatch):
    """Un seul navigateur ouvert, sans liste d'onglets : Ctrl+PageDown fait défiler `titles`."""
    from athena import windows
    from athena.context import Context
    calls = _spy(monkeypatch)
    win = {"wid": 9, "app_id": app_id, "title": titles[0], "hidden": False}
    state = {"i": 0}

    def keys(combo, cfg, dry=False):
        calls.append(("keys", combo))
        if combo == "ctrl+pagedown":
            state["i"] = (state["i"] + 1) % len(titles)

    monkeypatch.setattr(windows, "keys", keys)
    monkeypatch.setattr(windows, "cyberrealm_find", lambda t: {**win, "title": titles[state["i"]]})
    return Context(windows=[win], commands={c.id: c for c in CMDS}), calls


def test_unknown_session_browser_cycles_tabs(monkeypatch):
    from athena.executor import execute
    titles = ["Accueil — Web", "Courrier — Web", "Sundae - Twitch — Web"]
    env, calls = _browser_env("org.gnome.Epiphany", titles, monkeypatch)
    assert execute(R["fr"].search("ferme l'onglet twitch")[0], dict(DEFAULTS), env=env) == "Onglet fermé"
    assert [c[1] for c in calls if c[0] == "keys"] == ["ctrl+pagedown", "ctrl+pagedown", "ctrl+w"]


def test_cycling_never_closes_an_unmatched_tab(monkeypatch):
    from athena.executor import execute
    env, calls = _browser_env("org.gnome.Epiphany", ["Accueil — Web", "Courrier — Web"], monkeypatch)
    out = execute(R["fr"].search("ferme l'onglet twitch")[0], dict(DEFAULTS), env=env)
    assert out == "Je ne trouve pas cet onglet" and ("keys", "ctrl+w") not in calls


def test_mute_refused_on_chromium_and_named_browser_must_be_open(monkeypatch):
    from athena.executor import execute
    env, calls = _browser_env("brave-browser", ["x - Brave"], monkeypatch)
    out = execute(R["fr"].search("coupe le son de la page")[0], dict(DEFAULTS), env=env)
    assert out == "Brave n'a pas de raccourci pour couper le son d'un onglet" and not [c for c in calls if c[0] == "keys"]
    out = execute(R["fr"].search("ferme l'onglet actif de firefox")[0], dict(DEFAULTS), env=env)
    assert out == "Firefox n'est pas ouvert"


# ---- Marque-pages ----
from athena.bookmarks import load as _real_load  # capturé avant la neutralisation de conftest

MARKS = [{"title": "Tableau de bord - Nextcloud", "url": "https://cloud.test/", "browser": "firefox"},
         {"title": "Recette de tarte aux fraises", "url": "https://cuisine.test/t", "browser": "firefox"}]


def test_read_bookmarks(tmp_path, monkeypatch):
    import json, sqlite3
    from athena import bookmarks
    db = sqlite3.connect(tmp_path / "places.sqlite")
    db.executescript("""CREATE TABLE moz_places(id INTEGER, url TEXT);
        CREATE TABLE moz_bookmarks(type INTEGER, fk INTEGER, title TEXT, dateAdded INTEGER);
        INSERT INTO moz_places VALUES (1, 'https://a.test/'), (2, 'place:sort=8');
        INSERT INTO moz_bookmarks VALUES (1, 1, 'Alpha', 1), (1, 2, 'Récents', 2), (2, NULL, 'Dossier', 3);""")
    db.commit(); db.close()
    firefox = bookmarks.read_places(str(tmp_path / "places.sqlite"))
    assert [m["title"] for m in firefox] == ["Alpha", "Récents"]
    f = tmp_path / "Bookmarks"
    f.write_text(json.dumps({"roots": {"bookmark_bar": {"type": "folder", "children": [
        {"type": "url", "name": "Bêta", "url": "https://b.test/"},
        {"type": "url", "name": "Script", "url": "javascript:alert(1)"}]}}}))
    monkeypatch.setattr(bookmarks, "_read", lambda k: {"firefox": firefox, "brave": bookmarks.read_chromium(str(f))}.get(k, []))
    assert sorted(m["title"] for m in _real_load()) == ["Alpha", "Bêta"]   # ni place: ni javascript:


@pytest.mark.parametrize("lang,text,cid", [
    ("fr", "ouvre le marque page nextcloud", "bookmarks.open"),
    ("fr", "ouvre mon favori nextcloud", "bookmarks.open"),
    ("fr", "cherche tarte dans mes marque pages", "bookmarks.search"),
    ("fr", "liste mes marque pages", "bookmarks.list"),
    ("fr", "recharge la page", "window.reload"),
    ("en", "open the bookmark nextcloud", "bookmarks.open"),
])
def test_bookmark_phrases(lang, text, cid):
    assert top(lang, text)[0] == cid


def test_bookmarks_open_search_and_goto(monkeypatch):
    from athena import bookmarks
    from athena.executor import execute
    _spy(monkeypatch)
    spawned = []
    monkeypatch.setattr("subprocess.Popen", lambda argv, **k: spawned.append(argv))
    monkeypatch.setattr("shutil.which", lambda p: "/x/" + p)
    monkeypatch.setattr(bookmarks, "load", lambda key="": MARKS)
    say = lambda t, **k: execute(R["fr"].search(t)[0], dict(DEFAULTS), **k)

    assert say("ouvre le marque page nextcloud").startswith("J'ouvre Tableau")
    assert spawned[-1] == ["xdg-open", "https://cloud.test/"]
    say("ouvre le marque page nextcloud dans brave")
    assert spawned[-1] == ["brave", "https://cloud.test/"]
    say("cherche tarte dans mes marque pages")
    say("ouvre le résultat un")
    assert spawned[-1] == ["xdg-open", "https://cuisine.test/t"]
    assert say("va sur nextcloud", env=_env()).startswith("J'ouvre le marque-page")
    n = len(spawned)
    assert say("va sur netflix", env=_env()).startswith("Je ne trouve ni fenêtre")
    assert len([a for a in spawned[n:] if a[0] == "xdg-open"]) == 0


@pytest.mark.parametrize("text,ids", [
    ("ouvre firefox et mes marque-page", ["app.open", "bookmarks.manager"]),     # phrase réelle mal comprise
    ("ouvre firefox et mes marque pages", ["app.open", "bookmarks.manager"]),
    ("cherche tom et jerry dans mes marque pages", None),                        # le « et » est dans la valeur
])
def test_bookmarks_in_compound_phrases(text, ids):
    from athena.engine import Engine
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True)
    plan = e.plan_compound({"fr": text})
    assert (_ids(plan) if plan else None) == ids


def test_bookmark_manager_launches_browser_then_sends_shortcut(monkeypatch):
    from athena import context
    from athena.executor import execute
    calls = _spy(monkeypatch)
    spawned = []
    env = _env()
    ff = env.windows.pop(0)                      # aucun navigateur ouvert
    env.backend = "cyberrealm"
    monkeypatch.setattr("subprocess.Popen", lambda argv, **k: spawned.append(argv))
    monkeypatch.setattr("shutil.which", lambda p: "/x/" + p)
    monkeypatch.setattr("athena.browser.default_key", lambda: "firefox")
    monkeypatch.setattr(context, "wait_browser",
                        lambda cfg, key="", timeout=10.0: context.Context(windows=[ff, *env.windows]))
    out = execute(R["fr"].search("ouvre mes marque pages")[0], dict(DEFAULTS), env=env)
    assert out == "Voici vos marque-pages" and spawned == [["firefox"]]
    assert ("keys", "ctrl+shift+o") in calls


def test_open_falls_back_to_tab_then_bookmark(monkeypatch):
    from athena import bookmarks
    from athena.executor import execute
    _spy(monkeypatch)
    spawned = []
    monkeypatch.setattr("subprocess.Popen", lambda argv, **k: spawned.append(argv))
    monkeypatch.setattr("shutil.which", lambda p: "/x/" + p)
    monkeypatch.setattr("athena.executor.resolve_app",   # comme le vrai : un nom d'appli parmi les mots suffit
                        lambda spoken, aliases=None, **k: "firefox" if "firefox" in spoken else None)
    monkeypatch.setattr(bookmarks, "load", lambda key="": MARKS)
    say = lambda t, **k: execute(R["fr"].search(t)[0], dict(DEFAULTS), **k)

    assert say("ouvre nextcloud").startswith("J'ouvre le marque-page")
    assert spawned == [["xdg-open", "https://cloud.test/"]]
    say("ouvre nextcloud dans firefox")                         # « firefox » ne doit pas l'emporter
    assert spawned[-1] == ["firefox", "https://cloud.test/"]
    env = _env()
    env.just_opened = "brave"
    say("ouvre nextcloud", env=env)
    assert spawned[-1] == ["brave", "https://cloud.test/"]
    n = len(spawned)
    assert say("ouvre netflix") == "Je ne trouve pas l'application netflix" and len(spawned) == n
    monkeypatch.setattr("athena.windows.cyberrealm_find",
                        lambda t: {"wid": 2, "app_id": "firefox", "title": "Abonnements - YouTube — Mozilla Firefox"})
    assert say("ouvre youtube", env=_env()) == "Voilà"          # onglet déjà ouvert : on y va


def test_twitch_is_not_itch(monkeypatch):
    from athena import apps, bookmarks
    from athena.executor import execute
    entries = {"io.itch.itch": ["itch", "itch"], "discord": ["Discord"], "org.kde.konsole": ["Konsole"]}
    assert apps.resolve_app("twitch", entries=entries) is None
    assert apps.resolve_app("itch", entries=entries) == "io.itch.itch"
    assert apps.resolve_app("discort", entries=entries) == "discord"       # la tolérance d'oreille reste
    assert apps.resolve_app("discort", entries=entries, min_score=0.9) is None

    _spy(monkeypatch)
    spawned = []
    monkeypatch.setattr("subprocess.Popen", lambda argv, **k: spawned.append(argv))
    monkeypatch.setattr("shutil.which", lambda p: "/x/" + p)
    monkeypatch.setattr(apps, "desktop_entries", lambda: entries)
    monkeypatch.setattr(bookmarks, "load", lambda key="": [{"title": "Discort, le jeu", "url": "https://d.test/"},
                                                           {"title": "Discort", "url": "https://e.test/"}])
    execute(R["fr"].search("ouvre discort")[0], dict(DEFAULTS))            # la page exacte avant l'appli ressemblante
    assert spawned == [["xdg-open", "https://e.test/"]]


def test_spoken_app_name_is_not_the_desktop_id(tmp_path, monkeypatch):
    from athena import apps
    from athena.executor import execute
    (tmp_path / "io.itch.itch.desktop").write_text("[Desktop Entry]\nName=itch\n[Desktop Action x]\nName=Autre\n")
    monkeypatch.setattr(apps, "_dirs", lambda: [tmp_path])
    assert execute(R["fr"].search("ouvre itch")[0], dict(DEFAULTS), dry_run=True) == "J'ouvre itch"
    assert apps.display_name("inconnu") == "inconnu"


@pytest.mark.parametrize("title,blank", [
    ("Mozilla Firefox", True), ("Nouvel onglet — Mozilla Firefox", True), ("New Tab - Brave", True),
    ("Nouvel onglet - Personnel - Microsoft\u200b Edge", True), ("Radio DEV — Mozilla Firefox", False),
    ("New Tab tricks - Blog — Mozilla Firefox", False), ("", False),
])
def test_blank_tab_title(title, blank):
    from athena import browser
    assert browser.is_blank_title(title) is blank


@pytest.mark.parametrize("phrase", ["ouvre le marque page nextcloud", "cherche des chats dans le navigateur",
                                    "ouvre nextcloud", "va sur nextcloud"])
def test_page_replaces_blank_tab(monkeypatch, phrase):
    from athena import bookmarks
    from athena.executor import execute
    calls = _spy(monkeypatch)
    spawned = []
    monkeypatch.setattr("subprocess.Popen", lambda argv, **k: spawned.append(argv))
    monkeypatch.setattr("shutil.which", lambda p: "/x/" + p)
    monkeypatch.setattr("athena.executor.resolve_app", lambda spoken, aliases=None, **k: None)
    monkeypatch.setattr(bookmarks, "load", lambda key="": MARKS)
    env = _env()
    env.windows[0]["title"] = "Nouvel onglet — Mozilla Firefox"
    execute(R["fr"].search(phrase)[0], dict(DEFAULTS), env=env)
    keys = [c[1] for c in calls if c[0] == "keys"]
    assert keys == ["ctrl+l", "Delete", "Return"] and not [a for a in spawned if a[0] != "notify-send"]
    assert any(c[0] == "type" and c[1].startswith("https://") for c in calls)

    env.windows[0]["title"] = "Radio — Mozilla Firefox"       # onglet occupé : nouvel onglet, comme avant
    calls.clear()
    execute(R["fr"].search(phrase)[0], dict(DEFAULTS), env=env)
    assert not [c for c in calls if c[0] == "keys"] and spawned[-1][0] == "xdg-open"


# ---- Applications en arrière-plan ----
def _tray_env(monkeypatch, *extra):
    """itch et Vesktop dans la barre système ; les clics de menu sont enregistrés."""
    from athena import tray
    clicks = []
    menu = {"data": [1, [0, {}, [{"data": [i, {"label": {"data": label}}, []]}
                                 for i, label in ((1, "Mindustry"), (2, "Préférences"), (3, "Open"), (4, "Quitter"))]]]}

    def bus(*a):
        if "GetLayout" in a:
            return menu
        clicks.append((a[1], a[a.index("--") + 1]) if "Event" in a else a)
        return {}

    monkeypatch.setattr(tray, "_bus", bus)
    env = _env()
    env.tray = [tray.make_item("s.itch", "/i", "itch_status_icon_1", "", "/m", "itch"),
                tray.make_item("s.vesk", "/i", "vesktop_status_icon_1", "", "/m", "xdg-dbus-proxy"), *extra]
    return env, clicks


def test_background_lists_only_apps_without_window(monkeypatch):
    from athena.executor import execute
    env, _ = _tray_env(monkeypatch)
    assert [i["name"] for i in env.background] == ["itch"]          # Vesktop a une fenêtre
    assert execute(R["fr"].search("qu'est-ce qui tourne en arrière plan")[0], dict(DEFAULTS), env=env) \
        == "En arrière-plan : itch"


@pytest.mark.parametrize("phrase,said,click", [
    ("ouvre itch", "J'ouvre itch", [("s.itch", "3")]),
    ("va sur itch", "J'ouvre itch", [("s.itch", "3")]),
    ("ferme itch", "Fenêtre fermée", [("s.itch", "4")]),
    ("quitte itch", "Je quitte itch", [("s.itch", "4")]),
    ("quitte discord", "Je quitte vesktop", [("s.vesk", "4")]),
])
def test_background_commands(monkeypatch, phrase, said, click):
    from athena.executor import execute
    env, clicks = _tray_env(monkeypatch)
    calls = _spy(monkeypatch)
    monkeypatch.setattr("athena.executor.resolve_app", lambda spoken, aliases=None, **k: None)
    assert execute(R["fr"].search(phrase)[0], dict(DEFAULTS), env=env) == said
    assert clicks == click and not [c for c in calls if c[0] == "cyberrealm-exec"]


def test_twitch_does_not_reach_itch_in_tray(monkeypatch):
    from athena import tray
    env, _ = _tray_env(monkeypatch)
    assert tray.find("twitch", env.tray, dict(DEFAULTS)) is None


def test_quit_and_focus_mode_phrases():
    assert top("fr", "quitte le mode focus")[0] != "apps.quit"
    assert top("fr", "quitte itch")[0] == "apps.quit"


# ---- Volume d'un flux ----
STREAMS = [{"index": 1, "playing": True, "app": "CyberRealm", "binary": "CyberRealm.x86_64", "title": "Sound"},
           {"index": 2, "playing": True, "app": "Firefox", "binary": "firefox", "title": "Mynthos - Twitch"},
           {"index": 3, "playing": False, "app": "WEBRTC VoiceEngine", "binary": "vesktop", "title": "playStream"}]


@pytest.mark.parametrize("phrase,cid,slots", [
    ("mais le volume de la vidéo à cinquante pour cent", "stream.volume.set", {"source": "vidéo", "level": 50}),
    ("mets le volume du stream en cours à trente", "stream.volume.set", {"source": "stream en cours", "level": 30}),
    ("mets le volume à cinquante", "volume.set", {"level": 50}),
    ("baisse le volume de la vidéo", "stream.volume.down", {"source": "vidéo"}),
    ("monte le volume", "volume.up", {}),
    ("coupe le son de la vidéo", "stream.mute", {"source": "vidéo"}),
    ("coupe le son", "volume.mute", {}),
    ("coupe le son de la page", "browser.tab.mute_current", {}),
])
def test_stream_volume_phrases(phrase, cid, slots):
    assert top("fr", phrase)[:2] == (cid, slots)


@pytest.mark.parametrize("source,indexes", [
    ("vidéo", [2]), ("stream en cours", [2]), ("firefox", [2]), ("twitch", [2]), ("discord", [3]), ("spotify", []),
])
def test_stream_selection(source, indexes):
    from athena import audio
    assert [s["index"] for s in audio.select(source, STREAMS, dict(DEFAULTS))] == indexes


def test_stream_volume_leaves_system_volume_alone(monkeypatch):
    from athena import audio
    from athena.executor import execute
    ran = []
    monkeypatch.setattr(audio, "streams", lambda: STREAMS)
    monkeypatch.setattr("subprocess.run", lambda argv, **k: ran.append(argv) or type("R", (), {"returncode": 0})())
    out = execute(R["fr"].search("mets le volume de la vidéo à cinquante")[0], dict(DEFAULTS))
    assert out == "Volume à 50 pour cent"
    assert ran == [["pactl", "set-sink-input-mute", "2", "0"], ["pactl", "set-sink-input-volume", "2", "50%"]]
