import pytest

from narrator.directing import Passage, direct, numbered, plan
from narrator.text import Sentence

STORY = [
    Sentence("A Cat.", paragraph=True),
    Sentence("One day a cat sat.", paragraph=True, scene=True),
    Sentence('"Who is there?', paragraph=True),
    Sentence('Tell me!"'),
    Sentence("It slept.", paragraph=True),
]


def test_the_model_sees_paragraphs_and_scenes():
    assert numbered(STORY) == (
        '1. A Cat.\n\n* * *\n\n2. One day a cat sat.\n\n3. "Who is there?\n4. Tell me!"\n\n5. It slept.\n'
    )


def test_a_good_plan():
    passages, wrong = plan(
        "1 | same | Bright welcome.\n2-4 | new | calm, then curious | hold 4\n\n5 | same | sleepy |", STORY
    )
    assert not wrong
    assert [(len(p.sentences), p.mood, p.new_scene, p.hold) for p in passages] == [
        (1, "bright welcome", False, False),
        (3, "calm, then curious", True, True),
        (1, "sleepy", False, False),
    ]
    assert passages[1].text == 'One day a cat sat.\n\n"Who is there? Tell me!"'


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        ("Here you are:\n1 | same | a\n2-5 | same | b", "not in the format"),
        ("1 | same | a\n3-5 | same | b", "should start at sentence 2"),
        ("1 | same | a\n2-9 | same | b", "end by 5"),
        ("1 | same | a\n2-4 | same | b", "stop at sentence 4"),
        ("1-2 | same | a\n3-5 | same | b", "scene break"),
        ("1 | same | a\n2-3 | same | b\n4-5 | same | c", "inside a speech"),
        ("1 | same | a\n2-5 | same | b | hold 3", "hold 3"),
        ("", "stop at sentence 0"),
    ],
)
def test_a_bad_plan(answer, problem):
    assert problem in " ".join(plan(answer, STORY)[1])


def test_a_very_long_speech_may_be_divided():
    part = "a" * 200 + "."
    story = [Sentence('"' + part, True), Sentence(part), Sentence(part + '" he said.')]
    assert not plan("1-2 | same | a\n3 | same | b", story)[1]


def test_quotes_that_are_not_in_pairs():
    story = [Sentence('"I went out.', True), Sentence('"Then I came home," he said.', True), Sentence("He slept.")]
    assert not plan("1 | same | a\n2-3 | same | b", story)[1]
    assert not plan("1 | same | a\n2 | same | b", [Sentence('It was 5" wide.', True), Sentence("He slept.")])[1]


def test_long_passages_are_split():
    long = [Sentence("x" * 300, paragraph=True), Sentence("y" * 300)]
    assert "split it" in " ".join(plan("1-2 | same | a", long)[1])
    assert not plan("1 | same | a", [Sentence("x" * 900)])[1]


def test_it_asks_again_and_sets_the_pauses():
    answers = iter(["nonsense", "1 | same | a\n2 | same | b | hold 2\n3-4 | same | c\n5 | same | d"])
    asked = []

    def ask(messages):
        asked.append([dict(m) for m in messages])
        return next(answers)

    assert [p.pause for p in direct(STORY, ask)] == [1.0, 1.6, 1.3, 1.0]
    assert "not in the format" in asked[1][-1]["content"]


def test_it_gives_up():
    with pytest.raises(RuntimeError, match="No usable directions"):
        direct(STORY, lambda _: "no")


def test_the_mood_is_in_the_instruction():
    assert "small children, sleepy. Unhurried" in Passage(STORY[:1], "sleepy").instruction
