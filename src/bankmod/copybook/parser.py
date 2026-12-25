"""Parse a fixed-format COBOL copybook into a tree of fields with offsets and lengths.

Supported: PIC X, 9, S and V, COMP-3, the SIGN clause, REDEFINES, OCCURS n TIMES, FILLER and
level 88. Anything else raises CopybookError: a clause that is skipped silently would shift every
field after it.
"""

from __future__ import annotations

import re
from pathlib import Path

from bankmod.copybook.model import Condition, CopybookError, Field, Kind, Sign

# A literal, a period that ends the sentence, a word (a period or comma inside it belongs to it), or
# a comma, which is only decoration
_TOKEN = re.compile(
    r"""\s*(?:("(?:[^"]|"")*"|'(?:[^']|'')*')|(\.)(?=\s|$)|((?:[^\s."',]|[.,](?=\S))+)|(,))"""
)
_USAGE = {
    "DISPLAY": "DISPLAY",
    "COMP-3": "COMP-3",
    "COMPUTATIONAL-3": "COMP-3",
    "PACKED-DECIMAL": "COMP-3",
}
_MAX_DIGITS = 31  # Enterprise COBOL with ARITH(EXTEND)


def parse_file(path: str | Path) -> Field:
    return parse(Path(path).read_text(encoding="ascii", errors="replace"))


def parse(source: str) -> Field:
    """Parse a copybook that describes one record (one level 01)."""
    root: Field | None = None
    stack: list[tuple[Field, str | None, Sign | None]] = []  # open levels, inherited USAGE and SIGN
    for words in _sentences(source):
        if not words[0].isdigit():
            raise CopybookError(f"expected a level number, found {words[0]}")
        level = int(words[0])
        if level == 88:
            if not stack:
                raise CopybookError("level 88 before any field")
            stack[-1][0].conditions.append(_condition(words))
            continue
        if not (level == 1 or 2 <= level <= 49):
            raise CopybookError(f"level {words[0]} is not supported")
        while stack and stack[-1][0].level >= level:
            stack.pop()
        if level == 1 and root is not None:
            raise CopybookError("more than one level 01")
        if level != 1 and not stack:
            raise CopybookError(f"level {words[0]} before level 01")
        inherited = stack[-1][1:] if stack else (None, None)
        item, usage, sign = _field(level, words[1:], *inherited)
        if stack:
            parent = stack[-1][0]
            if parent.kind is not Kind.GROUP or parent.picture:
                raise CopybookError(f"{parent.name} has a PICTURE and fields below it")
            if parent.children and parent.children[-1].level != level:
                raise CopybookError(f"{item.name}: level {level} does not match its siblings")
            parent.children.append(item)
        else:
            root = item
        stack.append((item, usage, sign))
    if root is None:
        raise CopybookError("no level 01")
    _place(root, 0)
    return root


def _sentences(source: str) -> list[list[str]]:
    """Split into sentences of words. Only columns 8 to 72 are code; column 7 marks a comment."""
    text = []
    for number, line in enumerate(source.splitlines(), 1):
        line = line.expandtabs(8)
        indicator = line[6:7]
        if indicator in ("*", "/"):
            continue
        if indicator not in ("", " "):
            raise CopybookError(f"line {number}: indicator {indicator!r} is not supported")
        text.append(line[7:72])
    code = "\n".join(text).rstrip()

    sentences: list[list[str]] = []
    words: list[str] = []
    position = 0
    while position < len(code):
        match = _TOKEN.match(code, position)
        if not match:
            raise CopybookError(f"cannot read {code[position:position + 20].strip()!r}")
        position = match.end()
        literal, period, word, _comma = match.groups()
        if period:
            if words:
                sentences.append(words)
            words = []
        elif literal:
            words.append(literal)
        elif word:
            words.append(word.upper())
    if words:
        raise CopybookError(f"missing period after {' '.join(words)}")
    return sentences


def _field(
    level: int, words: list[str], usage: str | None, sign: Sign | None
) -> tuple[Field, str | None, Sign | None]:
    clauses = {"PIC", "PICTURE", "USAGE", "SIGN", "REDEFINES", "OCCURS", "LEADING", "TRAILING"}
    name = "FILLER"
    if words and words[0] not in clauses and words[0] not in _USAGE:
        name = words.pop(0)
    item = Field(name=name, level=level)

    def take(what: str) -> str:
        if not words:
            raise CopybookError(f"{name}: {what} is missing")
        return words.pop(0)

    while words:
        word = words.pop(0)
        if word in ("PIC", "PICTURE"):
            if words[:1] == ["IS"]:
                words.pop(0)
            item.picture = take("the picture")
        elif word == "USAGE" or word in _USAGE:
            if word == "USAGE":
                if words[:1] == ["IS"]:
                    words.pop(0)
                word = take("the usage")
            if word not in _USAGE:
                raise CopybookError(f"{name}: USAGE {word} is not supported")
            usage = _USAGE[word]
        elif word in ("SIGN", "LEADING", "TRAILING"):
            if word == "SIGN":
                if words[:1] == ["IS"]:
                    words.pop(0)
                word = take("LEADING or TRAILING")
            if word not in ("LEADING", "TRAILING"):
                raise CopybookError(f"{name}: SIGN {word} is not supported")
            separate = words[:1] == ["SEPARATE"]
            if separate:
                words.pop(0)
                if words[:1] == ["CHARACTER"]:
                    words.pop(0)
            sign = Sign[word + ("_SEPARATE" if separate else "")]
        elif word == "REDEFINES":
            item.redefines = take("the redefined field")
        elif word == "OCCURS":
            count = take("the number of occurrences")
            if words[:1] == ["TIMES"]:
                words.pop(0)
            if not count.isdigit() or int(count) == 0 or words[:1] in (["TO"], ["DEPENDING"]):
                raise CopybookError(f"{name}: only OCCURS n TIMES is supported")
            item.occurs = int(count)
        else:
            raise CopybookError(f"{name}: {word} is not supported")
    if level == 1 and (item.occurs or item.redefines):
        raise CopybookError(f"{name}: OCCURS and REDEFINES are not allowed at level 01")
    if item.picture:
        _apply_picture(item, usage or "DISPLAY", sign)
    return item, usage, sign


def _apply_picture(item: Field, usage: str, sign: Sign | None) -> None:
    def repeat(match: re.Match[str]) -> str:
        return match[1] * int(match[2])

    symbols = re.sub(r"([X9])\((\d+)\)", repeat, item.picture)
    if re.fullmatch(r"X+", symbols):
        if usage != "DISPLAY":
            raise CopybookError(f"{item.name}: PIC X cannot be {usage}")
        item.kind, item.length = Kind.TEXT, len(symbols)
        return
    number = re.fullmatch(r"(S?)(9*)(?:V(9*))?", symbols)
    if not number or "9" not in symbols:
        raise CopybookError(f"{item.name}: PIC {item.picture} is not supported")
    item.scale = len(number[3] or "")
    item.digits = len(number[2]) + item.scale
    if item.digits > _MAX_DIGITS:
        raise CopybookError(f"{item.name}: more than {_MAX_DIGITS} digits")
    signed = bool(number[1])
    if usage == "COMP-3":
        item.kind = Kind.PACKED
        item.sign = Sign.TRAILING if signed else Sign.NONE
        item.length = item.digits // 2 + 1
    else:
        item.kind = Kind.DISPLAY
        item.sign = (sign or Sign.TRAILING) if signed else Sign.NONE
        item.length = item.digits + item.sign.separate


def _condition(words: list[str]) -> Condition:
    if len(words) < 4 or words[2] not in ("VALUE", "VALUES"):
        raise CopybookError(f"level 88 without VALUE: {' '.join(words)}")
    rest = words[3:]
    if rest[0] in ("IS", "ARE"):
        rest = rest[1:]
    values: list[tuple[str, str]] = []
    while rest:
        first = last = _literal(rest.pop(0))
        if rest[:1] in (["THRU"], ["THROUGH"]):
            if len(rest) < 2:
                raise CopybookError(f"{words[1]}: THRU without a value")
            last = _literal(rest[1])
            rest = rest[2:]
        values.append((first, last))
    return Condition(words[1], tuple(values))


def _literal(word: str) -> str:
    if word[0] in "\"'":
        return word[1:-1].replace(word[0] * 2, word[0])
    return word  # a number, or a figurative constant such as SPACES


def _place(item: Field, offset: int) -> None:
    """Set the offsets below a field, and the lengths of the groups."""
    item.offset = offset
    if item.kind is not Kind.GROUP:
        return
    if not item.children:
        raise CopybookError(f"{item.name} has no PICTURE and no fields below it")
    position = end = offset
    for index, child in enumerate(item.children):
        if child.redefines:
            target = next(
                (c for c in reversed(item.children[:index]) if c.name == child.redefines), None
            )
            if target is None:
                raise CopybookError(f"{child.name} redefines {child.redefines}, which is not there")
            position = target.offset
        else:
            position = end
        _place(child, position)
        end = max(end, position + child.total_length)
    item.length = end - offset
