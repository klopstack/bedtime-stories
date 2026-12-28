import pytest

from narrator import cli, library
from narrator.directing import Passage
from narrator.telling import Told

from .fakes import tone


@pytest.fixture(autouse=True)
def fake(monkeypatch):
    class Services:
        def __init__(self, _):
            pass

        def rest(self):
            pass

    def tell(story, _):
        if "broken" in story.sentences[-1].text:
            raise RuntimeError("no")
        return Told(tone(1), [Passage(story.sentences, "calm")])

    monkeypatch.setattr(cli, "Services", Services)
    monkeypatch.setattr(cli.Settings, "from_env", lambda _: None)
    monkeypatch.setattr(cli, "tell", tell)
    monkeypatch.setattr(library, "to_mp3", lambda sound, path, tags: path.write_bytes(b"mp3"))


def test_a_folder_goes_on_after_a_failure(tmp_path):
    inbox, out = tmp_path / "in", tmp_path / "out"
    inbox.mkdir()
    (inbox / "a-bad_one.txt").write_text("This is broken")
    (inbox / "rainy-day.txt").write_text("It rained.")
    assert cli.main([str(inbox), str(out), "--address", "http://x"]) == 1
    assert (inbox / "a-bad_one.txt").exists() and (inbox / "told/rainy-day.txt").exists()
    assert (out / "rainy-day.mp3").exists() and "Rainy day" in (out / "feed.xml").read_text()


def test_a_folder_that_cannot_be_written_is_told_before_the_work(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli, "tell", None)
    (tmp_path / "x.txt").write_text("It rained.")
    (tmp_path / "out").write_text("not a folder")
    with pytest.raises(SystemExit):
        cli.main([str(tmp_path / "x.txt"), str(tmp_path / "out")])
    assert "out" in capsys.readouterr().err


def test_told_texts_are_all_kept(tmp_path):
    for text in ("One.", "Two."):
        (tmp_path / "story.txt").write_text(text)
        assert cli.main([str(tmp_path), str(tmp_path / "out")]) == 0
    assert (tmp_path / "told/story.txt").read_text() == "One."
    assert (tmp_path / "told/story-2.txt").read_text() == "Two."


def test_one_file(tmp_path):
    (tmp_path / "x.txt").write_text("It rained.")
    assert cli.main([str(tmp_path / "x.txt"), str(tmp_path / "out"), "--title", "Rain"]) == 0
    assert (tmp_path / "out/rain.mp3").exists() and (tmp_path / "x.txt").exists()


def test_an_empty_folder_needs_no_models(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "Services", None)
    assert cli.main([str(tmp_path), str(tmp_path / "out"), "--address", "http://x"]) == 0
