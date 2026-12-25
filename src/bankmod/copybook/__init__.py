"""Copybook parser and fixed-width / COMP-3 / EBCDIC record codec (milestone M1)."""

from bankmod.copybook.codec import DecodeError, decode_record, encode_record
from bankmod.copybook.model import CopybookError, Field
from bankmod.copybook.parser import parse, parse_file

__all__ = [
    "CopybookError",
    "DecodeError",
    "Field",
    "decode_record",
    "encode_record",
    "parse",
    "parse_file",
]
