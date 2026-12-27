"""What people say. Which sentence it was decides what happens."""

from .book import How

_ASK = "[(can|could|will) you] [please]"
_MAY = "[(can|could) (I|we)] [please]"
_KIND = "[(bedtime|sleep|good night|goodnight)]"

# None: asks first when a story can go on.
SENTENCES: dict[How | None, list[str]] = {
    None: [
        f"{_ASK} (tell|read|play) [(me|us)] (a|some) {_KIND} (story|stories) [please]",
        f"{_MAY} (hear|have|listen to) a [(bedtime|sleep)] story [please]",
        "[please] (bedtime story|story time) [please]",
    ],
    "new": [
        f"{_ASK} (tell|read|play) [(me|us)] (a new|another|one more|a different|some new|some other) {_KIND} "
        "(story|stories) [please]",
        f"{_ASK} (tell|read|play) [(me|us)] (a|another|one more|a different|some) [new] {_KIND} (story|stories) "
        "(about|with) {topic}",
        f"{_MAY} (hear|have|listen to) (a new|another) [(bedtime|sleep)] story [please]",
        f"{_MAY} (hear|have|listen to) (a|another) [(bedtime|sleep)] story (about|with) {{topic}}",
        "[please] another story [please]",
    ],
    "next": [
        f"{_ASK} (tell|read|play) [(me|us)] the next (part|chapter|episode) [of (the|my|that|our) story] [please]",
        f"{_MAY} (hear|have|listen to) the next (part|chapter|episode) [of (the|my|that|our) story] [please]",
        "[please] [the] next (part|chapter) [please]",
    ],
    "continue": [
        "[(can|could|will) (you|we)] [please] (finish|keep going with|go on with) (the|my|that|our) "
        "[(last|bedtime)] story [please]",
    ],
}
