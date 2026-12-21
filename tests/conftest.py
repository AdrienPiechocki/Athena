import pytest


@pytest.fixture(autouse=True)
def _us_keyboard(monkeypatch):
    """Les tests ne dépendent pas du clavier de la machine : disposition US, sauf test explicite."""
    from athena import layout
    monkeypatch.setattr(layout, "detect_session", lambda: "us")


@pytest.fixture(autouse=True)
def _no_real_bookmarks(monkeypatch):
    """Les tests ne lisent jamais les marque-pages de la machine."""
    from athena import bookmarks
    monkeypatch.setattr(bookmarks, "load", lambda key="": [])
