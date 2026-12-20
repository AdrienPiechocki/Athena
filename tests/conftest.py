import pytest


@pytest.fixture(autouse=True)
def _us_keyboard(monkeypatch):
    """Les tests ne dépendent pas du clavier de la machine : disposition US, sauf test explicite."""
    from athena import layout
    monkeypatch.setattr(layout, "detect_session", lambda: "us")
