import httpx
import numpy as np
import pytest

from narrator import services
from narrator.services import Services, Settings
from narrator.sound import RATE

ENV = {
    "NARRATOR_DIRECTOR_URL": "http://llm/v1/",
    "NARRATOR_DIRECTOR_MODEL": "m",
    "NARRATOR_BREEZE_URL": "http://breeze",
    "NARRATOR_LISTENER_URL": "http://ears/v1",
    "NARRATOR_LISTENER_MODEL": "p",
}


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setattr(services, "WAIT", 0)
    (tmp_path / "voice.wav").write_bytes(b"RIFF")
    (tmp_path / "voice.txt").write_text("Exact words.\n")
    settings = Settings.from_env(ENV | {"NARRATOR_VOICE": str(tmp_path / "voice.wav")})
    return lambda answer: Services(settings, httpx.MockTransport(answer))


def test_missing_settings():
    with pytest.raises(ValueError, match="NARRATOR_VOICE"):
        Settings.from_env(ENV)


def test_ask(make):
    def answer(request):
        assert str(request.url) == "http://llm/v1/chat/completions"
        return httpx.Response(200, json={"choices": [{"message": {"content": "1 | same | a"}}]})

    assert make(answer).ask([]) == "1 | same | a"


def test_speak_waits_while_breeze_is_busy(make):
    calls = []

    def answer(request):
        calls.append(request.read())
        if len(calls) < 3:
            return httpx.Response(409, json={"error": "busy"})
        return httpx.Response(200, content=np.full(RATE, 16384, "<i2").tobytes())

    sound = make(answer).speak("Hello", "calm", 7)
    assert len(sound) == RATE and sound[0] == 0.5
    assert b"Exact words." in calls[0] and b"RIFF" in calls[0]


def test_errors_are_told(make):
    with pytest.raises(RuntimeError, match=r"No answer from http://breeze.*503"):
        make(lambda _: httpx.Response(503)).speak("Hello", "calm", 7)
    with pytest.raises(httpx.HTTPStatusError):
        make(lambda _: httpx.Response(400)).speak("Hello", "calm", 7)
    with pytest.raises(RuntimeError, match="no sound"):
        make(lambda _: httpx.Response(200, content=b"")).speak("Hello", "calm", 7)


def test_listen(make):
    word = {"word": "Hi", "start": 0, "end": 0.5}
    for answer in ({"words": [word]}, {"segments": [{"words": [word]}]}):
        heard = make(lambda _, a=answer: httpx.Response(200, json=a)).listen(np.zeros(100))
        assert [(h.word, h.end) for h in heard] == [("Hi", 0.5)]
    assert make(lambda _: httpx.Response(200, json={"text": ""})).listen(np.zeros(100)) == []
    with pytest.raises(RuntimeError, match="no times"):
        make(lambda _: httpx.Response(200, json={"text": "Hi"})).listen(np.zeros(100))
