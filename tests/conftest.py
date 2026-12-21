import os
import tempfile

import pytest

from athena import commands

# avant l'import des tests (qui chargent le catalogue) : ni vos commandes, ni vos réglages, ni vos programmes
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp(prefix="athena-test-")
commands._which = lambda program: program
# les extensions personnelles ne sont testées que sur demande (ATHENA_EXTENSIONS=…)
os.environ.setdefault("ATHENA_EXTENSIONS", os.path.join(os.environ["XDG_CONFIG_HOME"], "extensions"))
commands.extensions.load()


@pytest.fixture(autouse=True)
def _no_real_memory(monkeypatch, tmp_path_factory):
    """Les tests ne lisent ni n'écrivent la mémoire d'Athena."""
    from athena import memory
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path_factory.mktemp("data")))
    monkeypatch.setattr(memory, "_simulated", None)


@pytest.fixture(autouse=True)
def _us_keyboard(monkeypatch):
    """Les tests ne dépendent pas du clavier de la machine : disposition US, sauf test explicite."""
    from athena import layout
    monkeypatch.setattr(layout, "detect_session", lambda: "us")


@pytest.fixture(autouse=True)
def _no_real_streams(monkeypatch):
    """Les tests ne lisent ni ne règlent les flux audio de la machine."""
    from athena import audio
    monkeypatch.setattr(audio, "streams", lambda: [])


@pytest.fixture(autouse=True)
def _no_real_tray(monkeypatch):
    """Les tests n'interrogent ni ne pilotent les applications de la machine."""
    from athena import tray
    monkeypatch.setattr(tray, "items", lambda: [])
    monkeypatch.setattr(tray, "_bus", lambda *a: None)


@pytest.fixture(autouse=True)
def _no_real_bookmarks(monkeypatch):
    """Les tests ne lisent jamais les marque-pages de la machine."""
    from athena import bookmarks
    monkeypatch.setattr(bookmarks, "load", lambda key="": [])


@pytest.fixture(autouse=True)
def _no_real_browser_extension(monkeypatch, tmp_path_factory):
    """Les tests ne parlent jamais à l'extension Firefox de la machine."""
    import os
    from athena import web
    real, session, empty = web.socket_dir, os.environ.get("XDG_RUNTIME_DIR"), tmp_path_factory.mktemp("run")
    monkeypatch.setattr(web, "socket_dir",   # un test peut choisir son dossier ; jamais celui de la session
                        lambda: empty if os.environ.get("XDG_RUNTIME_DIR") == session else real())


@pytest.fixture(autouse=True)
def _no_real_selection(monkeypatch):
    """Les tests ne lisent ni n'écrivent la sélection et le presse-papiers de la machine."""
    from athena import selection
    monkeypatch.setattr(selection, "get", lambda: "")
    monkeypatch.setattr(selection, "pasted", lambda: "")
    monkeypatch.setattr(selection, "copy", lambda text: True)
    monkeypatch.setattr(selection, "show", lambda text: None)


@pytest.fixture(autouse=True)
def _no_real_player(monkeypatch):
    """Les tests ne touchent jamais aux lecteurs de la machine."""
    from athena import player
    monkeypatch.setattr(player, "_run", lambda *a: "")


@pytest.fixture(autouse=True)
def _no_accessibility(monkeypatch):
    """Ni registre d'accessibilité ni lecture des vraies applications pendant les tests."""
    from athena import appui
    monkeypatch.setattr(appui, "start_registry", lambda: False)
    monkeypatch.setattr(appui, "_helper", lambda *a, **k: "")
