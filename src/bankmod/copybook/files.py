"""Read the records of a file."""

from __future__ import annotations

from collections.abc import Iterator
from typing import BinaryIO

LINES = "lines"  # LINE SEQUENTIAL: text lines, GnuCOBOL drops the trailing spaces
FIXED = "fixed"  # RECFM=FB: records of the same length with nothing between them


def read_records(file: BinaryIO, length: int, form: str) -> Iterator[bytes]:
    if form == FIXED:
        while record := file.read(length):
            if len(record) != length:
                raise ValueError(f"the file ends with {len(record)} bytes of a {length}-byte record")
            yield record
        return
    for number, line in enumerate(file, 1):
        record = line.removesuffix(b"\n")
        if len(record) > length:
            raise ValueError(f"line {number} has {len(record)} bytes, the record only {length}")
        yield record.ljust(length)
