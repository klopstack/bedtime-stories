"""Understand the answers to "a new story, or keep going with X?" and "one, X, two, Y, or three, Z?"."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import Literal

from .stories import topic_words, words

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


# Words around a choice that change nothing about it. A story only starts when nothing else was said: there are too
# many ways to say "not that one", "wait a second" or "is the first one scary?" to list them.
_SOFT = {"please", "um", "uh", "hmm", "oh", "yes", "yeah", "yep", "okay", "ok", "the", "number", "story", "option"}
_AROUND = _SOFT | set(
    re.findall(
        "[a-z]+",
        """
        a an one i we you me us d ll s it that this like want would to hear have play choose pick take
        let think maybe can could do tell read listen about with of and in on for my again just really mom
        mommy mama mum mummy dad daddy papa
        thank thanks wanna
        """,
    )
)
_NUMBERS = [("1", "one"), ("2", "two"), ("3", "three")]
_ORDINALS = [("1st", "first"), ("2nd", "second"), ("3rd", "third")]
_MISHEARD = [("won",), ("to", "too"), ("free", "tree")]  # a lonely number, as speech to text writes it
# They can be in a title, too, but alone they do not mean that one.
_NOT_A_TITLE = set(
    re.findall(
        "[a-z]+",
        """
        no not don t never stop skip wait what where who when why how is are was did had heard already but
        except new other another different else more next something anything any all good night goodnight
        done bye bed sleep home go say said
        """,
    )
)
_YOU_PICK = (
    r"((can )?you (can )?(choose|pick|decide)( one)?( for (me|us))?|surprise( me| us)?|"
    r"any(thing| one| of (them|those|these))?|"
    r"either( one)?|whichever( one)?|whatever( you (like|want))?|all of them|"
    r"(i )?(don t|dont) (care|know|mind)(?! (any|all|either))( which( one)?)?|"
    r"(it )?(doesn t|doesnt) matter|(i m )?not sure)"
)


def _by_title(s: str, titles: Sequence[str]) -> tuple[int | None, str]:
    """The title that was said as a whole, and what was said besides."""
    names = [re.sub(r"^ (the|a|an) ", " ", _plain(title)) for title in titles]
    said = sorted((len(name), index) for index, name in enumerate(names) if name.strip() and name in s)
    if not said:
        return None, s
    index = said[-1][1]  # the longest: "Why Is Snow White?" and not "Snow White"
    return index, s.replace(names[index], " ", 1)


def _by_number(said: list[str], count: int) -> int | None:
    """The number, when nothing else was said."""
    lonely = [word for word in said if word not in _SOFT]
    if len(lonely) == 1:
        for index in range(count):
            if lonely[0] in (*_NUMBERS[index], *_ORDINALS[index], *_MISHEARD[index]):
                return index
    found, rest = set(), []
    for at, word in enumerate(said):
        before, after = said[at - 1] if at else "", said[at + 1] if at + 1 < len(said) else ""
        # "The second", "second one", but not "a second" or "one second".
        if word == "last" or any(word in names for names in _ORDINALS):
            if before in ("the", "that", "this", "number") or after in ("one", "story"):
                found.add(count - 1 if word == "last" else next(i for i, n in enumerate(_ORDINALS) if word in n))
            else:
                rest.append(word)
        elif word in ("1", "2", "two", "3", "three") or (word == "one" and before == "number"):
            found.add(next(i for i, n in enumerate(_NUMBERS) if word in n))
        elif word not in _AROUND:
            rest.append(word)
    # "I want one", but not "can I pick one".
    asks = {"pick", "choose", "think"} & set(said) and {"can", "could", "let", "want", "wanna", "have", "like"} & set(
        said
    )
    if not found and "one" in said and not asks and not {"the", "that", "this"} & set(said):
        found = {0}
    if rest or len(found) != 1 or (index := found.pop()) >= count:
        return None
    return index


def _by_words(said: list[str], titles: Sequence[str]) -> int | None:
    """The only title with these words, when there are no others."""
    rest = [word for word in said if word not in _AROUND]
    # "I'm sleepy" and "that's scary" are not about a title.
    if not topic_words(" ".join(rest)) or _NOT_A_TITLE & set(said) or re.search(r"\b(that|it) s\b", " ".join(said)):
        return None
    fits = [
        index
        for index, title in enumerate(titles)
        if all(word in _plain(title).split() or (words(word) and words(word) <= words(title)) for word in rest)
    ]
    return fits[0] if len(fits) == 1 else None


def understand_choice(said: str, titles: Sequence[str]) -> int | Literal["other", "none", "unclear"]:
    """Which of the titles, by number or by its words, counted from 0. "other" is none of them, but another one."""
    s = re.sub(r"^ (what|how) about | (let s )?go with | (sounds|is) good $", " ", _plain(said))
    # "No, the second one." "No moon" is something else.
    if len(titles) > 1:  # with one story left it refuses that one
        s = re.sub(r"^ no (?=(the|number|two|three|second|third|last|i want|i said) )", " ", s).replace(" i said ", " ")
    if len(titles) == 3:
        s = s.replace(" middle one ", " second one ")
    whole, besides = _by_title(s, titles)
    if whole is not None and set(besides.split()) <= _AROUND:
        return whole
    number = r"(one|two|three|first|second|third|last|1|2|3)"
    if re.search(rf" {number} (one )?(and|or) (the )?{number} ", s):
        return "unclear"
    # "We read the first one" was before, "can we read the first one" is now.
    if re.search(r"(?<! can)(?<! could) (we|i) (just )?read | have read ", s):
        return "unclear"
    if (index := _by_number(s.split(), len(titles))) is not None:
        return index
    soft = "|".join(sorted(_SOFT | {"mom", "mommy", "mama", "mum", "mummy", "dad", "daddy", "papa", "thanks"}))
    if re.fullmatch(rf" (({soft}) )*({_YOU_PICK} (({soft}) )*)+", s):
        return 0
    if len(titles) == 1 and re.fullmatch(
        rf" (({soft}|sure|yup) )*(yes|yeah|yep|yup|sure|okay|ok|please|"
        rf"(play |do |i want )?(it|that one|this one)|i do) (({soft}) )*",
        s,
    ):
        return 0
    if (index := _by_words(s.split(), titles)) is not None:
        return index

    # From here on nothing starts.
    def has(pattern: str) -> bool:
        return re.search(f" {pattern} ", s) is not None

    these = r"(them|these|those)"
    if has(r"(say|said|repeat)"):  # the same stories once more
        return "unclear"
    if (
        has(r"(something|anything|what|who|someone) else")
        or has(
            rf"({_NOT}|didn t|none|neither|never|heard|know|had) ([a-z]+ )?"
            rf"((all|any|one|both|either) )?((of|for) )?{these}"
        )
        or has(rf"(none|neither|not any)( of {these})?")
        or (
            whole is None
            and has(r"(other|others|another|different|more|new|next)")
            and not has(r"(no more|no other|nothing else)")
        )
    ):
        return "other"
    if whole is None and (
        has(
            r"(no thanks|no thank you|no stor(y|ies)|no more|nothing|never ?mind|stop|cancel|enough|go away|all done|"
            r"i m done|that s all|good ?night|not (tonight|now|today)|"
            r"(don t|dont) want (a |any |to hear a )?stor(y|ies))"
        )
        or re.fullmatch(rf" (({soft}) )*((no|nope|nah|done) )+(({soft}) )*", s)
    ):
        return "none"
    return "unclear"
