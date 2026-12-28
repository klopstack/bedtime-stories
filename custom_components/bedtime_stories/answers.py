"""Understand the answers to "a new story, or keep going with X?" and "one, X, two, Y, or three, Z?"."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Literal

from .stories import topic_words

type Choice = Literal["new", "continue", "after", "none", "unclear"]

_ON = r"(continue|carry on|resume|keep|go on|go back|finish)"
_NOT = r"(don t|dont|do not|not)"


def _plain(text: str) -> str:
    return " " + " ".join(re.sub(r"[^a-z0-9 ]", " ", text.lower()).split()) + " "


def understand(said: str, title: str, unfinished: bool) -> Choice:
    """What to do. `title` is the story that was offered, stopped in the middle when `unfinished`."""
    s = _plain(said)
    # The title was in the question, so it can be in the answer: "the next part of The New Neighbor" is not "new".
    name = re.sub(r"^(the|a|an) ", "", _plain(title).strip())
    if name:
        s = s.replace(f" {name} ", " thisone ").replace(f" {name}s ", " thisone ")
    s = re.sub(r" (don t|dont|do not|never) stop ", " keep going ", s)

    def has(pattern: str) -> bool:
        return re.search(f" {pattern} ", s) is not None

    go_on: Choice = "after" if unfinished and has(r"next (part|chapter|one)") else "continue"
    if has(_NOT + r" (want |to |hear |have |a |an )*(new|another|different)"):
        return go_on
    if has(_NOT + r" (want |to |hear |have |the |that )*(next|part|same|old|thisone)"):
        return "new"
    # Not on with that one. A new one only when they say so.
    if has(r"(don t|dont|do not|not|didn t) (want |to |like |feel like |really )*" + _ON):
        return "new" if has(r"(new|different|another|other|else)") else "unclear"
    if has(
        r"(no more|enough|no story|no stories|nothing|none|neither|never ?mind|stop|cancel|no thank you|no thanks|"
        r"don t want|go away|done|good ?night|not (tonight|now|today))"
    ) or (
        has(r"(that s|it s|i m|we re) (ok|okay|all right|alright|fine|good|all)")
        and not has(r"(yes|yeah|yep|next|new|continue|carry on|resume|keep|go on|finish)")
    ):
        return "none"
    if has(
        r"(next|continue|carry on|resume|keep (going|on|reading|listening|playing|it going)|go on|go back to it|finish|"
        r"where (i|we|it|you) (left|stopped|were))"
    ):
        return go_on
    if has(r"(new|different|another|other|else|first|knew)"):
        return "new"
    # Any other "not": ask for clear words, rather than start something that was refused.
    if has(r"(not|don t|dont|didn t|already)"):
        return "unclear"
    if has(r"(thisone|part|chapter|last|old|same|again|second|rest|that one|yes|yeah|yep|sure|okay|ok|more)"):
        return go_on
    if set(re.findall(r"[a-z0-9]{4,}", name)) & set(s.split()):
        return go_on
    return "none" if has(r"(no|nope|nah)") else "unclear"


# As speech to text writes a lonely number, too.
_NUMBERS = [r"(1|1st|one|won|first)", r"(2|2nd|two|to|too|second)", r"(3|3rd|three|free|tree|third)"]
_AROUND = (
    r"(number|story|option|the|a|one|please|i|we|d|ll|like|want|would|to|hear|have|play|choose|pick|take|let s|um|uh|"
    r"yes|yeah|okay|ok|no)"
)


def understand_choice(said: str, titles: Sequence[str]) -> int | Literal["other", "none", "unclear"]:
    """Which of the titles, by number or by its words, counted from 0. "other" is none of them, but another one."""
    s = _plain(said)

    def has(pattern: str) -> bool:
        return re.search(f" {pattern} ", s) is not None

    numbers = [*_NUMBERS[: len(titles) - 1], rf"({_NUMBERS[len(titles) - 1][1:-1]}|last)"]
    # Nothing but the number: "the second one, please", "to".
    for index, number in enumerate(numbers):
        if re.fullmatch(rf" ({_AROUND} )*?{number}( (one|story|please))* ", s) and not (
            index == 0 and has(r"(1st|2|2nd|two|second|3|3rd|three|third|last)")
        ):
            return index
    if len(titles) == 1 and has(r"(yes|yeah|yep|sure|okay|ok|please|that one)") and not has(_NOT):
        return 0
    refused = has(rf"({_NOT}|didn t|none|neither|no)")
    if not refused or has(r"(not sure|don t know|dont know)"):
        # The words that only one title has.
        per_title = [topic_words(title) for title in titles]
        heard = topic_words(said)
        scores = [len(heard & (mine - set().union(*(o for o in per_title if o is not mine)))) for mine in per_title]
        if max(scores) and scores.count(max(scores)) == 1:
            return scores.index(max(scores))
        named = [
            i
            for i, number in enumerate([r"(1|number one|first)", r"(2|two|second)", r"(3|three|third|last)"])
            if has(number)
        ]
        if has(r"(one|two|three|first|second|third) (or|and) (the )?(one|two|three|second|third|last)"):
            return "unclear"
        if len(named) == 1 and named[0] < len(titles):
            return named[0]
    if has(
        r"(you (choose|pick|decide)|surprise( me| us)?|any( one| of them)?|whichever|whatever|don t care|dont care|"
        r"doesn t matter|don t know|dont know|not sure|all of them)"
    ):
        return 0
    if has(r"(none of (them|these|those)|other|others|another|else|different|more|new|neither)") and not has(
        r"(no more|nothing else)"
    ):
        return "other"
    if has(
        r"(no|nope|nah|none|nothing|never ?mind|stop|cancel|enough|go away|done|good ?night|"
        r"not (tonight|now|today)|no more|don t want|dont want)"
    ):
        return "none"
    return "unclear"
