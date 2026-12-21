"""Volume de la musique : par MPRIS, pas par les flux audio."""
import pytest

from athena import audio, player
from athena.config import DEFAULTS
from athena.engine import Engine
from athena.executor import execute
from test_situation import CMDS, env, ids

BROWSER = [("firefox.instance_1_15", "Playing"), ("plasma-browser-integration", "Playing")]


@pytest.mark.parametrize("found,chosen", [
    (BROWSER, ["plasma-browser-integration"]),
    (BROWSER + [("elisa", "Playing")], ["elisa"]),
    (BROWSER + [("elisa", "Paused")], ["plasma-browser-integration"]),
    ([("spotify", "Paused")], ["spotify"]), ([], []),
])
def test_which_player(found, chosen):
    assert player.music(found) == chosen


@pytest.mark.parametrize("text,value", [
    ("baisse la musique", "0.1-"), ("monte le volume de la musique", "0.1+"), ("mets la musique à 40", "0.40"),
    ("mets le volume de la musique à 25", "0.25"), ("coupe le son de la musique", "0"),
])
def test_music_goes_through_the_player(text, value, monkeypatch, capsys):
    monkeypatch.setattr(player, "players", lambda: [("elisa", "Playing")])
    monkeypatch.setattr(audio, "streams", lambda: pytest.fail("flux PipeWire"))
    e = Engine(dict(DEFAULTS), CMDS, dry_run=True)
    execute(e.best_match({"fr": text}), e.cfg, True, env("youtube"))
    assert f"'elisa', 'volume', '{value}'" in capsys.readouterr().out


@pytest.mark.parametrize("text,cmd", [
    ("baisse le volume", "volume.down"), ("mets la musique", "media.play"), ("mets le volume à 30", "volume.set"),
])
def test_other_volumes_unchanged(text, cmd):
    assert ids("youtube", text) == [cmd]
