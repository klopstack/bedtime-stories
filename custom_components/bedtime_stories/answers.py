"""Understand the answer to "a new story, or keep going with X?"."""

from __future__ import annotations

import re
from typing import Literal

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
