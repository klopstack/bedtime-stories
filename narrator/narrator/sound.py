"""Work on the recordings: pauses, levels, joining. Sound is a numpy array between -1 and 1 at RATE."""

from __future__ import annotations

import io
import subprocess
import wave
from collections.abc import Sequence
from pathlib import Path

import numpy as np

RATE = 24000
FRAME = RATE // 100  # 10 ms
QUIET = -42  # dB; below it is a pause
SILENT = -45  # dB; below it is nothing, at the ends
SHORT_PAUSE = 0.75  # seconds; a pause between paragraphs is made at least this long
HEAD, TAIL = 0.15, 0.25  # seconds kept around the words, so that no soft sound is lost


class NoSoundError(RuntimeError):
    """The narrator said nothing."""


type Sound = np.ndarray
type Pause = tuple[int, int]  # first and last + 1 frame


def level(sound: Sound) -> float:
    """In dB."""
    return float(20 * np.log10(np.sqrt((sound**2).mean()) + 1e-9)) if len(sound) else -180.0


def levels(sound: Sound) -> Sound:
    """The level of each frame."""
    frames = sound[: len(sound) // FRAME * FRAME].reshape(-1, FRAME)
    return 20 * np.log10(np.sqrt((frames**2).mean(axis=1)) + 1e-9)


def to_wav(sound: Sound) -> bytes:
    """As a WAV file."""
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(RATE)
        file.writeframes((np.clip(sound, -1, 1) * 32767).astype("<i2").tobytes())
    return out.getvalue()


def find_pause(heard: Sound, start: float, end: float) -> Pause | None:
    """The longest pause that touches the time between `start` and `end` (seconds), in full length."""
    first, last = max(0, int(start * 100)), min(len(heard), int(end * 100))
    best: Pause | None = None
    index = first
    while index < last:
        if heard[index] >= QUIET:
            index += 1
            continue
        begin = finish = index
        while finish < len(heard) and heard[finish] < QUIET:
            finish += 1
        while begin > 0 and heard[begin - 1] < QUIET:
            begin -= 1
        if finish - begin >= 8 and (best is None or finish - begin > best[1] - best[0]):
            best = (begin, finish)
        index = finish
    return best


def lengthen(sound: Sound, pause: Pause) -> tuple[int, Sound]:
    """Where to put what in, so that the pause is long enough.

    It is the quietest part of the pause itself, backwards and forwards: no cut can be heard, and no dead silence.
    """
    begin, finish = pause
    missing = SHORT_PAUSE - (finish - begin) / 100
    if missing < 0.04:
        return 0, sound[:0]
    times = int(np.ceil(missing / 2 / ((finish - begin) / 100 * 0.45)))
    half = int(missing / 2 / times * RATE)
    places = range(begin * FRAME + half, finish * FRAME + 1, FRAME // 4)
    place = min(places, key=lambda at: float((sound[at - half : at] ** 2).sum()))
    part = sound[place - half : place]
    return place, np.concatenate([part[::-1], part] * times)


def trim(sound: Sound, pauses: Sequence[Pause]) -> tuple[Sound, float]:
    """Without the silence around it and with long enough pauses; and how loud the words are."""
    heard = levels(sound)
    loud = np.where(heard > SILENT)[0]
    if not len(loud):
        raise NoSoundError("The recording is silent")
    start = max(0, loud[0] * FRAME - int(HEAD * RATE))
    end = min(len(sound), (loud[-1] + 1) * FRAME + int(TAIL * RATE))
    out, at = [], start
    for pause in sorted(pauses):
        place, more = lengthen(sound, pause)
        if len(more) and at < place < end:
            out += [sound[at:place], more]
            at = place
    out.append(sound[at:end])
    words = heard[heard > SILENT + 5]
    return np.concatenate(out), float(10 * np.log10(np.mean(10 ** ((words if len(words) else heard[loud]) / 10))))


def join(recordings: Sequence[tuple[Sound, Sequence[Pause]]], pauses: Sequence[float]) -> tuple[Sound, list[float]]:
    """All passages after each other, and at which second each begins."""
    trimmed = [trim(sound, inside) for sound, inside in recordings]
    middle = float(np.median([loudness for _, loudness in trimmed]))
    out = [np.zeros(int(0.4 * RATE))]
    begins, length = [], len(out[0])
    for index, ((sound, loudness), pause) in enumerate(zip(trimmed, pauses, strict=True)):
        # Nearly the same level; an excited passage stays a little louder.
        sound = sound * 10 ** (0.7 * (middle - loudness) / 20)
        fade_in, fade_out = min(int(0.02 * RATE), len(sound)), min(int(0.08 * RATE), len(sound))
        sound[:fade_in] *= np.linspace(0, 1, fade_in)
        sound[-fade_out:] *= np.linspace(1, 0, fade_out) ** 0.7
        silence = np.zeros(int(RATE * max(0.05, pause - HEAD - TAIL)) if index else 0)
        out += [silence, sound]
        begins.append((length + len(silence)) / RATE)
        length += len(silence) + len(sound)
    whole = np.concatenate([*out, np.zeros(RATE)])
    # A very soft room, so that the silence is not dead.
    room = np.convolve(np.random.default_rng(1).standard_normal(len(whole)), np.ones(6) / 6, "same")
    whole = whole + room * 10 ** (-66 / 20) / room.std()
    return whole / max(1.0, float(np.abs(whole).max()) / 0.97), begins


def to_mp3(sound: Sound, path: Path, tags: dict[str, str]) -> None:
    """Write an MP3 at the loudness of a podcast. Needs ffmpeg."""
    command = ["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "-"]
    command += ["-af", "loudnorm=I=-18:TP=-1.5:LRA=11", "-ar", "44100", "-b:a", "192k"]
    for name, value in tags.items():
        command += ["-metadata", f"{name}={value}"]
    done = subprocess.run([*command, "-f", "mp3", str(path)], input=sound.astype("<f4").tobytes(), capture_output=True)
    if done.returncode:
        raise RuntimeError(f"ffmpeg failed: {done.stderr.decode(errors='replace')[-300:]}")
