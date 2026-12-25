"""The bankmod command."""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

from bankmod.copybook import codec, files, parser
from bankmod.copybook.model import CopybookError, Field, Kind


def main(argv: list[str] | None = None) -> int:
    top = argparse.ArgumentParser(prog="bankmod", description=__doc__)
    commands = top.add_subparsers(required=True, metavar="COMMAND")

    copybook = commands.add_parser("copybook", help="work with a copybook")
    actions = copybook.add_subparsers(required=True, metavar="ACTION")
    show = actions.add_parser("show", help="print the fields with offsets and lengths")
    show.add_argument("copybook", type=Path)
    show.set_defaults(run=_show)

    convert = commands.add_parser(
        "convert", help="decode a data file to JSON lines (numbers become strings, to stay exact)"
    )
    convert.add_argument("--copybook", type=Path, required=True)
    convert.add_argument("--in", dest="input", type=Path, required=True)
    convert.add_argument("--out", type=Path, required=True)
    convert.add_argument("--encoding", choices=sorted(codec.ENCODINGS), default="ascii")
    convert.add_argument(
        "--format",
        choices=[files.LINES, files.FIXED],
        help="text lines, or fixed-length records (default: lines, fixed for EBCDIC)",
    )
    convert.add_argument(
        "--bad-fields",
        choices=["stop", "null"],
        default="stop",
        help="a field that cannot be decoded ends the run, or becomes null and is reported",
    )
    convert.set_defaults(run=_convert)

    args = top.parse_args(argv)
    try:
        return args.run(args)
    except (CopybookError, OSError, ValueError) as error:
        print(f"bankmod: {error}", file=sys.stderr)
        return 1


def _show(args: argparse.Namespace) -> int:
    layout = parser.parse_file(args.copybook)
    print(f"{'LEVEL AND NAME':<34}{'OFFSET':>7}{'LENGTH':>7}  {'TYPE':<9}PICTURE")
    _show_field(layout, 0)
    print(f"record length {layout.length}")
    return 0


def _show_field(item: Field, depth: int) -> None:
    label = f"{'  ' * depth}{item.level:02d} {item.name}"
    notes = [item.picture] if item.picture else []
    if item.kind is Kind.DISPLAY and item.sign.separate:
        notes.append(f"sign {item.sign.value}")
    if item.redefines:
        notes.append(f"redefines {item.redefines}")
    if item.occurs:
        notes.append(f"occurs {item.occurs}")
    line = f"{label:<34}{item.offset:>7}{item.length:>7}  {item.kind.value:<9}{', '.join(notes)}"
    print(line.rstrip())
    for condition in item.conditions:
        values = ", ".join(a if a == b else f"{a} thru {b}" for a, b in condition.values)
        print(f"{'  ' * (depth + 1)}88 {condition.name} = {values}")
    for child in item.children:
        _show_field(child, depth + 1)


def _convert(args: argparse.Namespace) -> int:
    form = args.format or (files.FIXED if args.encoding == "ebcdic" else files.LINES)
    layout = parser.parse_file(args.copybook)
    if form == files.LINES:
        if args.encoding == "ebcdic":
            raise ValueError("EBCDIC files have fixed-length records, not lines")
        if any(item.kind is Kind.PACKED for item in layout.walk()):
            raise ValueError("a COMP-3 byte can look like a line end: use --format fixed")
    count = bad = 0

    def report(error: codec.DecodeError) -> None:
        nonlocal bad
        bad += 1
        print(f"record {count}: {error}", file=sys.stderr)

    on_error = report if args.bad_fields == "null" else None
    # A run that fails must not leave a file that looks complete
    partial = args.out.with_name(args.out.name + ".part")
    with args.input.open("rb") as source, partial.open("w", encoding="utf-8") as target:
        for record in files.read_records(source, layout.length, form):
            count += 1
            try:
                values = codec.decode_record(layout, record, args.encoding, on_error)
            except codec.DecodeError as error:
                raise ValueError(f"record {count}: {error}") from error
            target.write(json.dumps(values, default=_json, ensure_ascii=False) + "\n")
    partial.replace(args.out)
    print(f"{count} records converted" + (f", {bad} bad fields set to null" if bad else ""))
    return 0


def _json(value: object) -> str:
    if isinstance(value, Decimal):
        return format(value, "f")
    raise TypeError(type(value))
