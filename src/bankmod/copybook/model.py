"""The layout of a record: what the parser produces and the codec reads."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from enum import Enum


class CopybookError(ValueError):
    """The copybook is invalid, or uses something that is not supported."""


class Kind(Enum):
    GROUP = "group"
    TEXT = "text"  # PIC X
    DISPLAY = "display"  # PIC 9, one digit per byte
    PACKED = "comp-3"  # two digits per byte, the sign in the last half byte


class Sign(Enum):
    NONE = "unsigned"
    TRAILING = "trailing"  # in the zone of the last digit, the COBOL default
    LEADING = "leading"
    TRAILING_SEPARATE = "trailing separate"  # a byte of its own, + or -
    LEADING_SEPARATE = "leading separate"

    @property
    def separate(self) -> bool:
        return self in (Sign.TRAILING_SEPARATE, Sign.LEADING_SEPARATE)


@dataclass(frozen=True)
class Condition:
    """A level 88 name. Each value is a (first, last) range; both are equal for a single value."""

    name: str
    values: tuple[tuple[str, str], ...]


@dataclass
class Field:
    name: str
    level: int
    kind: Kind = Kind.GROUP
    picture: str = ""
    digits: int = 0  # numeric fields: all digits
    scale: int = 0  # numeric fields: digits after the V
    sign: Sign = Sign.NONE
    offset: int = 0  # from the start of the record, for the first occurrence
    length: int = 0  # of one occurrence
    occurs: int | None = None
    redefines: str | None = None
    children: list[Field] = field(default_factory=list)
    conditions: list[Condition] = field(default_factory=list)

    @property
    def is_filler(self) -> bool:
        return self.name == "FILLER"

    @property
    def total_length(self) -> int:
        return self.length * (self.occurs or 1)

    def walk(self) -> Iterator[Field]:
        """This field and everything below it, in the order of the copybook."""
        yield self
        for child in self.children:
            yield from child.walk()

    def find(self, name: str) -> Field:
        for item in self.walk():
            if item.name == name.upper():
                return item
        raise KeyError(name)
