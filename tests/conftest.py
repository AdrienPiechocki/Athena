import pytest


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
