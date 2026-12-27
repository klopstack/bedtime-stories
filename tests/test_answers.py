"""What people answer when they are asked."""

import pytest

from custom_components.bedtime_stories.answers import understand


@pytest.mark.parametrize(
    ("title", "said", "want"),
    [
        ("The Transfer Student", "A new story, please.", "new"),
        ("The Transfer Student", "new", "new"),
        ("The Transfer Student", "a different one", "new"),
        ("The Transfer Student", "the next part", "continue"),
        ("The Transfer Student", "Next part!", "continue"),
        ("The Transfer Student", "the last one", "continue"),
        ("The Transfer Student", "yes", "continue"),
        ("The Transfer Student", "the transfer student", "continue"),
        ("The Transfer Student", "continue", "continue"),
        ("The Transfer Student", "part four", "continue"),
        ("The Transfer Student", "finish it", "continue"),
        ("The Transfer Student", "carry on", "continue"),
        ("The Transfer Student", "resume", "continue"),
        ("The Transfer Student", "keep reading", "continue"),
        ("The Transfer Student", "okay", "continue"),
        ("The Transfer Student", "sure", "continue"),
        ("The Transfer Student", "where we were", "continue"),
        ("The Transfer Student", "okay, a new one", "new"),
        ("The Transfer Student", "okay, stop", "none"),
        ("The Transfer Student", "from where we stopped", "continue"),
        ("The Transfer Student", "keep going with the transfer student", "continue"),
        ("The Transfer Student", "no story", "none"),
        ("The Transfer Student", "never mind", "none"),
        ("The Transfer Student", "stop", "none"),
        ("The Transfer Student", "no", "none"),
        ("The Transfer Student", "banana", "unclear"),
        ("The New Neighbor", "the next part of The New Neighbor", "continue"),
        ("The New Neighbor", "the new neighbor", "continue"),
        ("The New Neighbor", "a new story", "new"),
        ("The First Snow", "I want to hear the next part of The First Snow", "continue"),
        ("The Bus Stop", "next part of The Bus Stop", "continue"),
        ("The Bus Stop", "the bus stop please", "continue"),
        ("The Barn", "I don't want a new story, the next part", "continue"),
        ("The Barn", "not the next part, a new story", "new"),
        ("The Barn", "no, a new one", "new"),
        ("The Barn", "I don't want a story", "none"),
        ("Don, the Runaway Dog", "Don the runaway dog", "continue"),
        ("Jack's Hat", "Jack's hat", "continue"),
        ("The New Neighbor", "the new neighbors", "continue"),
        ("The Barn", "no, that's okay", "none"),
        ("The Barn", "no that's all right", "none"),
        ("The Barn", "that's enough", "none"),
        ("The Barn", "no more stories", "none"),
        ("The Barn", "no more", "none"),
        ("The Barn", "nope", "none"),
        ("The Barn", "not tonight", "none"),
        ("The Barn", "we're done", "none"),
        ("The Barn", "go away", "none"),
        ("The Barn", "no thank you", "none"),
        ("The Barn", "I'm good", "none"),
        ("The Barn", "no, not that one", "unclear"),
        ("The Barn", "not again", "unclear"),
        ("The Barn", "no, not again", "unclear"),
        ("The Barn", "I don't like that one", "unclear"),
        ("The Barn", "no, I already heard that", "unclear"),
        ("The Barn", "not the last one", "unclear"),
        ("The Barn", "no don't continue, new story", "new"),
        ("The Barn", "don't keep going", "unclear"),
        ("The Barn", "I do not want to finish it", "unclear"),
        ("The Barn", "I don't want to keep going", "unclear"),
        ("The Barn", "I don't want to keep going, a different one", "new"),
        ("The Barn", "keep going, don't stop", "continue"),
        ("The Barn", "don't stop", "continue"),
        ("The Barn", "keep going, it's good", "continue"),
        ("The Barn", "please keep going", "continue"),
        ("The Barn", "keep going", "continue"),
        ("The Barn", "yes that's fine", "continue"),
        ("The Barn", "the same one again", "continue"),
        ("The Barn", "I already heard this, the next part", "continue"),
        ("The Barn", "something else", "new"),
    ],
)
def test_answer(title, said, want):
    assert understand(said, title, unfinished=False) == want
    # In the middle of a story "the next part" is another one than the rest of this one.
    assert understand(said, title, unfinished=True) in (want, "after" if want == "continue" else want)


@pytest.mark.parametrize(
    ("said", "unfinished", "want"),
    [
        ("yes", True, "continue"),
        ("the next part", True, "after"),
        ("the next chapter please", True, "after"),
        ("the next part", False, "continue"),
        ("keep going", True, "continue"),
        ("a new one", True, "new"),
        ("", True, "unclear"),
    ],
)
def test_next_or_continue(said, unfinished, want):
    assert understand(said, "The Barn", unfinished) == want
