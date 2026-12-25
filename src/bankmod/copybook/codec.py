"""Decode records into dicts and encode them again.

Numbers are Decimal, never float. Text loses its trailing spaces. A group is a nested dict and an
OCCURS field a list; FILLER is left out. A field that REDEFINES another one appears next to it.

Both ASCII and EBCDIC (code page 037) are read field by field: COMP-3 has no characters, so
translating a whole record from EBCDIC would destroy its packed fields.
"""

from __future__ import annotations

from collections.abc import Callable
from decimal import Decimal
from typing import Any

from bankmod.copybook.model import Field, Kind, Sign

ENCODINGS = {"ascii": "latin-1", "ebcdic": "cp037"}

# The sign in the zone of a digit. EBCDIC: C (+), D (-), F (unsigned).
_EBCDIC_ZONES = {0xF: 1, 0xC: 1, 0xD: -1}
# ASCII: GnuCOBOL adds 0x40 to a negative digit ("p" to "y"). Files translated from EBCDIC hold
# the characters that the EBCDIC bytes stand for: "{", "A" to "I" (+), "}", "J" to "R" (-).
_ASCII_SIGNED = (
    {ord("0") + d: (d, 1) for d in range(10)}
    | {ord("p") + d: (d, -1) for d in range(10)}
    | {ord(c): (d, 1) for d, c in enumerate("{ABCDEFGHI")}
    | {ord(c): (d, -1) for d, c in enumerate("}JKLMNOPQR")}
)


class DecodeError(ValueError):
    """A field does not hold what its picture says."""

    def __init__(self, name: str, raw: bytes, reason: str) -> None:
        super().__init__(f"{name}: {reason} (hex {raw.hex(' ')})")
        self.name, self.raw, self.reason = name, raw, reason


OnError = Callable[[DecodeError], None]


def decode_record(
    layout: Field, data: bytes, encoding: str = "ascii", on_error: OnError | None = None
) -> dict[str, Any]:
    """Decode one record. A bad field raises DecodeError, or calls on_error and becomes None."""
    if len(data) != layout.length:
        raise ValueError(f"{layout.name} is {layout.length} bytes, the record has {len(data)}")
    if layout.kind is not Kind.GROUP:
        return {layout.name: _decode(layout, data, 0, encoding, on_error)}
    return _decode(layout, data, 0, encoding, on_error)


def _decode(
    item: Field, data: bytes, shift: int, encoding: str, on_error: OnError | None
) -> Any:
    if item.kind is Kind.GROUP:
        return {
            child.name: _decode_all(child, data, shift, encoding, on_error)
            for child in item.children
            if not child.is_filler
        }
    raw = data[item.offset + shift : item.offset + shift + item.length]
    try:
        return decode_field(item, raw, encoding)
    except DecodeError as error:
        if on_error is None:
            raise
        on_error(error)
        return None


def _decode_all(
    item: Field, data: bytes, shift: int, encoding: str, on_error: OnError | None
) -> Any:
    if item.occurs is None:
        return _decode(item, data, shift, encoding, on_error)
    return [
        _decode(item, data, shift + i * item.length, encoding, on_error)
        for i in range(item.occurs)
    ]


def decode_field(item: Field, raw: bytes, encoding: str = "ascii") -> str | Decimal:
    codec = ENCODINGS[encoding]
    if item.kind is Kind.TEXT:
        return raw.decode(codec).rstrip(" ")
    if item.kind is Kind.PACKED:
        digits, sign = _unpack(item, raw)
    else:
        digits, sign = _undisplay(item, raw, encoding)
    # Built from the digits: arithmetic would round to the precision of the decimal context
    negative = sign < 0 and any(digits)
    return Decimal((int(negative), tuple(digits), -item.scale))


def _unpack(item: Field, raw: bytes) -> tuple[list[int], int]:
    halves = [half for byte in raw for half in (byte >> 4, byte & 0xF)]
    sign = halves.pop()
    if any(digit > 9 for digit in halves):
        raise DecodeError(item.name, raw, "invalid digit in a COMP-3 field")
    if sign < 0xA:
        raise DecodeError(item.name, raw, "invalid sign in a COMP-3 field")
    negative = sign in (0xB, 0xD)
    if negative and item.sign is Sign.NONE:
        raise DecodeError(item.name, raw, "a negative sign in an unsigned COMP-3 field")
    # An even number of digits leaves the first half byte unused
    if len(halves) > item.digits and halves.pop(0) != 0:
        raise DecodeError(item.name, raw, "the COMP-3 field holds more digits than its picture")
    return halves, -1 if negative else 1


def _undisplay(item: Field, raw: bytes, encoding: str) -> tuple[list[int], int]:
    codec, sign, body = ENCODINGS[encoding], 1, raw
    if item.sign.separate:
        leading = item.sign is Sign.LEADING_SEPARATE
        mark, body = (raw[:1], raw[1:]) if leading else (raw[-1:], raw[:-1])
        if mark.decode(codec) not in ("+", "-"):
            raise DecodeError(item.name, raw, "the sign is not + or -")
        sign = -1 if mark.decode(codec) == "-" else 1
    signed_at = {Sign.LEADING: 0, Sign.TRAILING: len(body) - 1}.get(item.sign)
    digits = []
    for index, byte in enumerate(body):
        if index == signed_at:
            digit, sign = _zoned(item, raw, byte, encoding)
        else:
            digit = byte - (0xF0 if encoding == "ebcdic" else 0x30)
        if not 0 <= digit <= 9:
            raise DecodeError(item.name, raw, "not numeric")
        digits.append(digit)
    return digits, sign


def _zoned(item: Field, raw: bytes, byte: int, encoding: str) -> tuple[int, int]:
    if encoding == "ebcdic":
        if byte >> 4 in _EBCDIC_ZONES:
            return byte & 0xF, _EBCDIC_ZONES[byte >> 4]
    elif byte in _ASCII_SIGNED:
        return _ASCII_SIGNED[byte]
    raise DecodeError(item.name, raw, "not numeric")


def encode_record(layout: Field, values: dict[str, Any], encoding: str = "ascii") -> bytes:
    """The opposite of decode_record. FILLER becomes spaces, a missing field is a KeyError.

    A field that REDEFINES another one is ignored: the first description of the bytes counts.
    """
    data = bytearray(" ".encode(ENCODINGS[encoding]) * layout.length)
    _encode(layout, values, data, 0, encoding)
    return bytes(data)


def _encode(item: Field, value: Any, data: bytearray, shift: int, encoding: str) -> None:
    if item.kind is not Kind.GROUP:
        start = item.offset + shift
        data[start : start + item.length] = encode_field(item, value, encoding)
        return
    for child in item.children:
        if child.is_filler or child.redefines:
            continue
        entries = value[child.name] if child.occurs else [value[child.name]]
        if len(entries) != (child.occurs or 1):
            raise ValueError(f"{child.name}: {child.occurs} occurrences, got {len(entries)}")
        for index, entry in enumerate(entries):
            _encode(child, entry, data, shift + index * child.length, encoding)


def encode_field(item: Field, value: str | Decimal | int, encoding: str = "ascii") -> bytes:
    codec = ENCODINGS[encoding]
    if item.kind is Kind.TEXT:
        text = str(value).encode(codec)
        if len(text) > item.length:
            raise ValueError(f"{item.name}: {value!r} is longer than {item.length}")
        return text.ljust(item.length, " ".encode(codec))
    if isinstance(value, float):
        raise TypeError(f"{item.name}: a float is not exact, use Decimal")
    number = Decimal(value)
    if not number.is_finite():
        raise ValueError(f"{item.name}: {value} is not a number")
    negative, digits, exponent = number.as_tuple()
    whole = int("".join(map(str, digits)))
    power = exponent + item.scale
    if power < 0 and whole % 10**-power:
        raise ValueError(f"{item.name}: {value} has more than {item.scale} decimals")
    whole = whole * 10**power if power >= 0 else whole // 10**-power
    if whole >= 10**item.digits:
        raise ValueError(f"{item.name}: {value} does not fit PIC {item.picture}")
    negative = bool(negative and whole)
    if negative and item.sign is Sign.NONE:
        raise ValueError(f"{item.name}: {value} is negative and the field has no sign")
    text = str(whole).zfill(item.digits)
    if item.kind is Kind.PACKED:
        sign = "f" if item.sign is Sign.NONE else "d" if negative else "c"
        return bytes.fromhex((text + sign).zfill(item.length * 2))
    if item.sign.separate:
        mark = "-" if negative else "+"
        text = mark + text if item.sign is Sign.LEADING_SEPARATE else text + mark
        return text.encode(codec)
    data = bytearray(text.encode(codec))
    if item.sign is not Sign.NONE:
        at = 0 if item.sign is Sign.LEADING else -1
        if encoding == "ebcdic":
            data[at] = data[at] & 0xF | (0xD0 if negative else 0xC0)
        elif negative:
            data[at] += 0x40
    return bytes(data)
