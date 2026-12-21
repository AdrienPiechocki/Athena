"""Backends de bureau : sorties simulées des outils (sway, hyprland, x11, kde, gnome) + chaîne de saisie."""
import json

import pytest

from athena import desktop, windows
from athena.config import DEFAULTS

SWAY_TREE = {"type": "root", "nodes": [{"type": "output", "nodes": [{"type": "workspace", "nodes": [
    {"id": 10, "type": "con", "pid": 111, "app_id": "firefox", "name": "Sundae - Twitch — Mozilla Firefox",
     "focused": False, "nodes": [], "floating_nodes": []},
    {"id": 11, "type": "con", "pid": 222, "app_id": None, "name": "terminal", "focused": True,
     "window_properties": {"class": "XTerm"}, "nodes": [], "floating_nodes": []},
], "floating_nodes": [{"id": 12, "type": "floating_con", "pid": 333, "app_id": "pavucontrol", "name": "Volume",
                       "focused": False, "nodes": [], "floating_nodes": []}]}], "floating_nodes": []}],
    "floating_nodes": []}

HYPR_CLIENTS = [{"address": "0xaaa", "class": "firefox", "title": "Radio — Mozilla Firefox", "hidden": False, "mapped": True},
                {"address": "0xbbb", "class": "kitty", "title": "zsh", "hidden": False, "mapped": True},
                {"address": "0xccc", "class": "ghost", "title": "x", "hidden": False, "mapped": False}]

WMCTRL = """0x04600003  0 Navigator.firefox  myhost Sundae - Twitch — Mozilla Firefox
0x04800004  1 konsole.konsole     myhost Shell - Konsole
0x05000001 -1 plasmashell.plasmashell myhost Bureau
"""


def fake_out(table):
    return lambda argv, timeout=5.0: table.get(tuple(argv))


def test_sway_backend(monkeypatch):
    monkeypatch.setattr(desktop, "_out", fake_out({("swaymsg", "-t", "get_tree"): json.dumps(SWAY_TREE)}))
    b = desktop.Sway()
    wins = {w["wid"]: w for w in b.windows()}
    assert set(wins) == {10, 11, 12}
    assert wins[11]["app_id"] == "XTerm"                              # fenêtre XWayland : classe X11
    assert b.active_id() == 11
    assert b.find(["firefox"])["wid"] == 10
    assert b.argv("close", 10) == ["swaymsg", "[con_id=10] kill"]
    assert b.argv("pin", 10) is None


def test_hyprland_backend(monkeypatch):
    monkeypatch.setattr(desktop, "_out", fake_out({
        ("hyprctl", "clients", "-j"): json.dumps(HYPR_CLIENTS),
        ("hyprctl", "activewindow", "-j"): json.dumps({"address": "0xbbb"})}))
    b = desktop.Hyprland()
    assert [w["wid"] for w in b.windows()] == ["0xaaa", "0xbbb"]       # fenêtre non mappée ignorée
    assert b.active_id() == "0xbbb"
    assert b.argv("focus", "0xaaa") == ["hyprctl", "dispatch", "focuswindow", "address:0xaaa"]
    monkeypatch.setattr(desktop, "_out", fake_out({("hyprctl", "activewindow", "-j"): "{}"}))
    assert b.active_id() is None


def test_x11_backend(monkeypatch):
    monkeypatch.setattr("shutil.which", lambda p: "/x/" + p)
    monkeypatch.setattr(desktop, "_out", fake_out({("wmctrl", "-lx"): WMCTRL, ("xdotool", "getactivewindow"): str(0x04800004)}))
    b = desktop.X11()
    wins = b.windows()
    assert wins[0] == {"wid": "0x04600003", "app_id": "Navigator.firefox",
                       "title": "Sundae - Twitch — Mozilla Firefox", "hidden": False}
    assert b.active_id() == "0x04800004"                               # identifiant décimal -> format wmctrl
    assert b.find(["konsole"])["wid"] == "0x04800004"                  # 'konsole.konsole' ~ 'konsole'
    assert b.argv("focus", "0x04600003") == ["wmctrl", "-i", "-a", "0x04600003"]


def test_kde_backend_best_effort(monkeypatch):
    monkeypatch.setattr(desktop, "_out", fake_out({
        ("kdotool", "search", "--name", "."): "{aaa}\n{bbb}\n",
        ("kdotool", "getwindowname", "{aaa}"): "Sundae - Twitch — Mozilla Firefox\n",
        ("kdotool", "getwindowclassname", "{aaa}"): "firefox\n",
        ("kdotool", "getwindowname", "{bbb}"): "\n",                    # sans titre : ignorée
        ("kdotool", "getactivewindow"): "{aaa}\n"}))
    b = desktop.Kde()
    assert [w["wid"] for w in b.windows()] == ["{aaa}"] and b.active_id() == "{aaa}"
    assert b.argv("focus", "{aaa}") == ["kdotool", "windowactivate", "{aaa}"]
    monkeypatch.setattr(desktop, "_out", fake_out({}))                  # kdotool qui ne répond pas : liste vide, pas d'exception
    assert b.windows() == [] and b.active_id() is None


def test_gnome_backend_best_effort(monkeypatch):
    b = desktop.Gnome()
    lst = b._call("List")
    monkeypatch.setattr(desktop, "_out", fake_out({
        tuple(lst): '[{"wm_class":"firefox","pid":1,"id":42},{"wm_class":"Nautilus","pid":2,"id":43}]',
        tuple(b._call("GetTitle", "uint32:42")): "Radio — Mozilla Firefox\n",
        tuple(b._call("GetTitle", "uint32:43")): "Fichiers\n",
        tuple(b._call("Details", "uint32:42")): '{"focus": false}',
        tuple(b._call("Details", "uint32:43")): '{"focus": true}'}))
    assert [(w["wid"], w["app_id"], w["title"]) for w in b.windows()] == [(42, "firefox", "Radio — Mozilla Firefox"),
                                                                           (43, "Nautilus", "Fichiers")]
    assert b.active_id() == 43
    assert b.argv("close", 42)[-2:] == ["org.gnome.Shell.Extensions.Windows.Close", "uint32:42"]


def test_detection_by_environment(monkeypatch):
    monkeypatch.setattr(windows, "cyberrealm_available", lambda: False)
    monkeypatch.setattr("shutil.which", lambda p: "/x/" + p)
    monkeypatch.setattr(desktop.Gnome, "_probe", False)
    for var in ("SWAYSOCK", "HYPRLAND_INSTANCE_SIGNATURE", "DISPLAY", "XDG_SESSION_TYPE", "XDG_CURRENT_DESKTOP"):
        monkeypatch.delenv(var, raising=False)
    assert desktop.get(DEFAULTS) is None                                # rien de reconnaissable
    monkeypatch.setenv("SWAYSOCK", "/run/sway.sock")
    assert desktop.get(DEFAULTS).name == "sway"
    monkeypatch.delenv("SWAYSOCK")
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "abc")
    assert desktop.get(DEFAULTS).name == "hyprland"
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE")
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "KDE")
    assert desktop.get(DEFAULTS).name == "kde"
    monkeypatch.setenv("XDG_CURRENT_DESKTOP", "i3")
    monkeypatch.setenv("DISPLAY", ":0")
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    assert desktop.get(DEFAULTS).name == "x11"
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")                   # xdotool/wmctrl ne voient que XWayland : pas choisi seul
    assert desktop.get(DEFAULTS) is None
    assert desktop.get({**DEFAULTS, "desktop": "sway"}) is None         # forcé mais indisponible
    monkeypatch.setattr(windows, "cyberrealm_available", lambda: True)
    assert desktop.get(DEFAULTS).name == "cyberrealm"                   # prioritaire


def test_actions_unsupported_or_failing_are_clean_errors(monkeypatch):
    monkeypatch.setattr(windows, "_run", lambda argv, dry: 1)
    with pytest.raises(windows.WindowError, match="pin"):
        desktop.Sway().act("pin", 1)                                    # pas de « pin » hors CyberRealm
    with pytest.raises(windows.WindowError, match="échoué"):
        desktop.Sway().act("focus", 1)


def test_context_and_close_guard_work_on_any_backend(monkeypatch):
    """Le contexte et la vérification du titre ne dépendent plus de CyberRealm."""
    from athena import browser, context
    from athena.executor import execute
    from athena.commands import load_commands
    from athena.retrieval import Retriever
    monkeypatch.setattr(windows, "cyberrealm_available", lambda: False)
    monkeypatch.setattr(desktop, "_out", fake_out({("swaymsg", "-t", "get_tree"): json.dumps(SWAY_TREE)}))
    monkeypatch.setattr("shutil.which", lambda p: "/x/" + p)
    monkeypatch.setenv("SWAYSOCK", "/run/sway.sock")
    monkeypatch.setattr(browser, "open_tabs", lambda keys=None: [])
    env = context.gather(DEFAULTS)
    assert env.backend == "sway" and env.active_app == "xterm" and "sway" in env.summary()
    calls = []
    monkeypatch.setattr(windows, "_run", lambda argv, dry: calls.append(argv) or 0)
    m = Retriever(load_commands(), "fr").search("ferme cette fenêtre")[0]
    assert execute(m, DEFAULTS, env=env) == "Fenêtre fermée" and calls == [["swaymsg", "[con_id=11] kill"]]
    # vérification de titre via sway (fenêtre Firefox au bon titre -> ok, sinon refus)
    monkeypatch.setattr(windows.time, "sleep", lambda s: None)
    windows.wait_title(["firefox"], "Sundae - Twitch", cfg=DEFAULTS)
    clock = iter(range(0, 1000, 2))
    monkeypatch.setattr(windows.time, "monotonic", lambda: next(clock))
    with pytest.raises(windows.WindowError, match="titre"):
        windows.wait_title(["firefox"], "Autre onglet", cfg=DEFAULTS)


def test_input_chain_falls_back(monkeypatch):
    """wtype échoue (KDE/GNOME : protocole absent) -> ydotool ; AZERTY : option presse-papiers."""
    monkeypatch.setattr(windows, "cyberrealm_available", lambda: False)
    monkeypatch.setattr("shutil.which", lambda p: "/x/" + p if p in ("wtype", "ydotool", "wl-copy") else None)
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    calls = []
    monkeypatch.setattr(windows, "_run", lambda argv, dry: calls.append(argv) or (1 if argv[0] == "wtype" else 0))
    windows.keys("ctrl+k", {})
    assert [c[0] for c in calls] == ["wtype", "ydotool"] and calls[1] == ["ydotool", "key", "29:1", "37:1", "37:0", "29:0"]
    calls.clear()
    windows.type_text("marie", {})
    assert calls[-1] == ["ydotool", "type", "--", "marie"]
    calls.clear()
    windows.type_text("marie", {"type_via_clipboard": True})
    assert calls[0] == ["wl-copy", "--", "marie"] and calls[-1][0] == "ydotool"   # puis Ctrl+V
    monkeypatch.setattr(windows, "_run", lambda argv, dry: 1)                     # rien ne marche : erreur claire
    with pytest.raises(windows.WindowError) as e:
        windows.keys("ctrl+k", {})
    assert e.value.code == "no_input" and "ydotool" in e.value.detail
