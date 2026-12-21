from array import array

from athena import models, speech

LOUD = array("h", [3000] * speech.BLOCK).tobytes()
HUSH = array("h", [50] * speech.BLOCK).tobytes()


def test_a_short_silence_ends_the_sentence():
    s = speech.Silence(0.3)
    words = lambda: ("athena ouvre firefox", "")
    assert not any(s.over(LOUD, words) for _ in range(10))
    assert [s.over(HUSH, words) for _ in range(3)] == [False, False, True]


def test_noise_new_words_or_no_words_do_not_end_it():
    s = speech.Silence(0.3)
    assert not any(s.over(LOUD, lambda: ("athena",)) for _ in range(10))
    assert not any(s.over(HUSH, lambda i=i: ("mot " * i,)) for i in range(10))
    s.reset()
    assert not any(s.over(HUSH, lambda: ("",)) for _ in range(10))
    assert not speech.Silence(0).over(HUSH, lambda: ("athena",))


def test_the_model_without_rnnlm_keeps_everything_else(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    model = models.models_dir() / "vosk-model-fr-0.22"
    for part in ("am", "rescore", "rnnlm"):
        (model / part).mkdir(parents=True)
    light = models.without_rnnlm(model)
    assert sorted(p.name for p in light.iterdir()) == ["am", "rescore"]
    assert models.without_rnnlm(model) == light and models.find_model("fr", {}) == model
    assert models.without_rnnlm(light) == light
