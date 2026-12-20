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
    monkeypatch.setattr("athena.engine.execute", lambda m, c, d: ran.append(m.command.id) or "")
    assert e.on_utterance({"fr": "athena éteins l'ordinateur", "en": ""}) == "confirm"
    assert e.on_utterance({"fr": "non", "en": ""}) == "cancelled" and not ran
    e.on_utterance({"fr": "athena éteins l'ordinateur", "en": ""})
    assert e.on_utterance({"fr": "oui", "en": ""}) == "executed" and ran == ["system.poweroff"]


@pytest.mark.parametrize("lang,text,cmd", [
    ("fr", "ouvre un nouvel onglet dans firefox", "firefox.newtab"),
    ("fr", "ouvre un nouvel onglet", "window.newtab"),
    ("fr", "affiche ma conversation discord avec kaybee", "discord.conversation"),
    ("fr", "affiche firefox", "window.focus"),
    ("en", "show my discord conversation with john", "discord.conversation"),
    ("en", "open a new tab in firefox", "firefox.newtab"),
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
    ("fr", "ferme l'onglet twitch", "firefox.tab.close"),
    ("fr", "va sur l'onglet youtube", "firefox.tab.goto"),
    ("fr", "va à l'onglet trois", "firefox.tab.number"),
    ("fr", "coupe le son de la page", "firefox.tab.mute_current"),
    ("fr", "coupe le son de l'onglet twitch", "firefox.tab.mute_named"),
    ("fr", "coupe le son", "volume.mute"),
    ("en", "close the twitch tab", "firefox.tab.close"),
    ("en", "go to tab 4", "firefox.tab.number"),
    ("en", "mute this tab", "firefox.tab.mute_current"),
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
    monkeypatch.setattr(browser, "resolve_tab", lambda s: {"title": "Sundae - Twitch"})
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
    monkeypatch.setattr(browser, "resolve_tab", lambda s: None)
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
    ("fr", "je veux aller sur l'onglet youtube", "firefox.tab.goto"),
    ("fr", "pourrais-tu éteindre l'ordinateur", "system.poweroff"),
    ("en", "i want you to open the browser", "web.browser"),
    ("en", "could you please turn the volume up", "volume.up"),
    ("en", "can you lock the screen", "system.lock"),
])
def test_natural_phrasing(lang, text, cmd):
    res = top(lang, text)
    assert res and res[0] == cmd and res[2] >= 0.6, res
