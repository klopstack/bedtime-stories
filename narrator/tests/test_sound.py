import shutil
import subprocess

import numpy as np
import pytest

from narrator.sound import QUIET, RATE, NoSoundError, find_pause, join, levels, to_mp3, trim

from .fakes import quiet, tone


def longest_pause(sound):
    best = run = 0
    for one in levels(sound) < QUIET:
        run = run + 1 if one else 0
        best = max(best, run)
    return best / 100


def test_a_pause_is_found_in_full_length():
    sound = np.concatenate([tone(1), quiet(1.2), tone(1)])
    begin, end = find_pause(levels(sound), 1.5, 1.7)
    assert (begin, end) == (pytest.approx(100, abs=1), pytest.approx(220, abs=1))
    assert find_pause(levels(sound), 0.1, 0.8) is None


def test_a_short_pause_gets_longer_without_a_click_or_dead_silence():
    sound = np.concatenate([tone(1), quiet(0.4), tone(1)])
    out, _ = trim(sound, [(100, 140)])
    assert longest_pause(out) == pytest.approx(0.75, abs=0.03)
    middle = out[int(1.05 * RATE) : int(1.7 * RATE)]
    assert np.abs(np.diff(middle)).max() < 0.01
    assert levels(middle).min() > -75


@pytest.mark.parametrize("seconds", [0.1, 0.2, 0.3, 0.6])
def test_every_short_pause_gets_long_enough(seconds):
    sound = np.concatenate([tone(1), quiet(seconds), tone(1)])
    out, _ = trim(sound, [(100, 100 + round(seconds * 100))])
    assert longest_pause(out) == pytest.approx(0.75, abs=0.05)


def test_the_narrators_own_pause_stays():
    sound = np.concatenate([tone(1), quiet(1.1), tone(1)])
    assert len(trim(sound, [(100, 210)])[0]) == len(sound)


def test_silence_is_an_error():
    with pytest.raises(NoSoundError, match="silent"):
        trim(np.zeros(RATE), [])


def test_joined_passages_have_the_same_level_and_the_pause():
    loud, soft = np.concatenate([quiet(0.5), tone(2), quiet(0.5)]), np.concatenate([tone(2) * 0.25, quiet(0.5)])
    whole, begins = join([(loud, []), (soft, [])], [1.0, 1.6])
    assert np.abs(whole).max() <= 0.98
    first, second = levels(whole)[100:200].mean(), levels(whole)[int(begins[1] * 100) + 50 :][:100].mean()
    assert first - second == pytest.approx(12 * 0.3, abs=0.5)
    assert longest_pause(whole[: int((begins[1] + 1) * RATE)]) == pytest.approx(1.6, abs=0.2)


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_an_mp3_with_tags(tmp_path):
    to_mp3(tone(2), tmp_path / "a.mp3", {"title": "Rain = wet"})
    shown = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration:format_tags", str(tmp_path / "a.mp3")],
        capture_output=True,
        text=True,
    ).stdout
    assert "Rain = wet" in shown and "duration=2." in shown
    with pytest.raises(RuntimeError, match="ffmpeg failed"):
        to_mp3(tone(2), tmp_path / "missing" / "a.mp3", {})
