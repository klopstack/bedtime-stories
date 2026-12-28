"""Which shows somebody may hear. Nothing in here knows Home Assistant."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Listener:
    """A person, or everybody without settings of their own."""

    age: float = 0
    also: Collection[str] = field(default=())  # shows, whatever their rating
    never: Collection[str] = field(default=())

    def may_hear(self, show: str, rating: float) -> bool:
        """`rating` is the age the show is for, 0 when it is for everybody."""
        return show not in self.never and (show in self.also or rating <= self.age)
