"""The three models, each behind a web address."""

from __future__ import annotations

import contextlib
import time
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import httpx
import numpy as np

from .checks import Heard
from .directing import Message
from .sound import RATE, NoSoundError, Sound, to_wav

STRENGTH = 2.5  # how much Breeze follows the direction; from about 4 it sounds harsh
TRIES = 5
WAIT = 5.0  # seconds, longer each time


@dataclass
class Settings:
    """Where the models are."""

    director_url: str  # OpenAI-compatible, ends in /v1
    director_model: str
    breeze_url: str  # breeze-server of Breeze-TTS-2.cpp
    listener_url: str  # OpenAI-compatible transcription with word times, ends in /v1
    listener_model: str
    voice: Path  # a WAV file, with its exact words in a text file of the same name

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> Settings:
        """NARRATOR_DIRECTOR_URL and so on."""
        names = [name for name in cls.__dataclass_fields__ if not env.get(f"NARRATOR_{name.upper()}")]
        if names:
            raise ValueError("Please set " + ", ".join(f"NARRATOR_{name.upper()}" for name in names))
        values = {name: env[f"NARRATOR_{name.upper()}"].rstrip("/") for name in cls.__dataclass_fields__}
        return cls(**{**values, "voice": Path(values["voice"])})


class Services:
    """Talks to the models."""

    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None) -> None:
        """`transport` is for the tests."""
        self._settings = settings
        self._http = httpx.Client(timeout=httpx.Timeout(900, connect=20), transport=transport)
        self._voice = settings.voice.read_bytes()
        self._voice_text = settings.voice.with_suffix(".txt").read_text(encoding="utf-8").strip()

    def _post(self, url: str, **what) -> httpx.Response:
        """Send it again when the model is busy or being loaded."""
        for attempt in range(1, TRIES + 1):
            try:
                answer = self._http.post(url, **what)
                if answer.status_code not in (409, 429) and answer.status_code < 500:
                    answer.raise_for_status()
                    return answer
                problem = f"{answer.status_code} {answer.text[:200]}"
            except httpx.TransportError as err:
                problem = repr(err)
            if attempt < TRIES:
                time.sleep(WAIT * attempt)
        raise RuntimeError(f"No answer from {url}: {problem}")

    def ask(self, messages: list[Message]) -> str:
        """The language model's answer."""
        body = {"model": self._settings.director_model, "messages": messages, "temperature": 0.6, "max_tokens": 24000}
        answer = self._post(f"{self._settings.director_url}/chat/completions", json=body)
        return answer.json()["choices"][0]["message"]["content"] or ""

    def speak(self, text: str, instruction: str, seed: int) -> Sound:
        """The text in the narrator's voice."""
        answer = self._post(
            f"{self._settings.breeze_url}/v1/audio/speech",
            data={
                "text": text,
                "instruction": instruction,
                "ref_text": self._voice_text,
                "cfg_scale": str(STRENGTH),
                "seed": str(seed),
                "split_chars": "0",
            },
            files={"ref_audio": ("voice.wav", self._voice, "audio/wav")},
        )
        sound = np.frombuffer(answer.content[: len(answer.content) // 2 * 2], "<i2") / 32768
        if len(sound) < RATE // 4:
            raise NoSoundError(f"Breeze gave no sound for: {text[:60]}")
        return sound

    def listen(self, sound: Sound) -> list[Heard]:
        """The words in it, and when."""
        answer = self._post(
            f"{self._settings.listener_url}/audio/transcriptions",
            data={
                "model": self._settings.listener_model,
                "response_format": "verbose_json",
                "timestamp_granularities[]": "word",
            },
            files={"file": ("sound.wav", to_wav(sound), "audio/wav")},
        ).json()
        found = answer.get("words") or [w for part in answer.get("segments") or [] for w in part.get("words") or []]
        if not found and (answer.get("text") or "").strip():
            raise RuntimeError("The speech-to-text service gives no times of words")
        return [Heard(w["word"], float(w["start"]), float(w["end"])) for w in found]

    def rest(self) -> None:
        """Let Breeze free the graphics card. It loads again by itself."""
        with contextlib.suppress(httpx.HTTPError):
            self._http.post(f"{self._settings.breeze_url}/v1/unload", timeout=30)
