"""The bankmod command."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import psycopg

from bankmod import db, load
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

    database = commands.add_parser("db", help="work with the database in DATABASE_URL")
    actions = database.add_subparsers(required=True, metavar="ACTION")
    init = actions.add_parser("init", help="create the tables and views that do not exist yet")
    init.set_defaults(run=_db_init)

    load_day = commands.add_parser(
        "load", help="load the accounts and the journal of the last closed business day"
    )
    load_day.add_argument("date", type=_business_date, metavar="YYYYMMDD")
    for option, variable, default, text in (
        ("--work-dir", "WORK_DIR", "work", "work directory of the batch"),
        ("--programs", "BANKMOD_BIN", "bin", "directory of acctunld"),
        ("--copybooks", "BANKMOD_COPYBOOKS", "legacy/copybooks", "directory of the copybooks"),
    ):
        load_day.add_argument(
            option, type=Path, default=os.environ.get(variable, default),
            help=f"{text} (default: ${variable} or {default})",
        )
    load_day.set_defaults(run=_load)

    args = top.parse_args(argv)
    try:
        return args.run(args)
    except (CopybookError, OSError, ValueError, psycopg.Error) as error:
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


def _business_date(text: str) -> date:
    # strptime alone would also take 2026121 as a date
    if len(text) != 8 or not text.isdigit():
        raise argparse.ArgumentTypeError(f"{text!r} is not a date like 20261214")
    try:
        return datetime.strptime(text, "%Y%m%d").date()
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def _db_init(args: argparse.Namespace) -> int:
    with db.connect("db init") as conn:
        db.init(conn)
    print("the database is ready")
    return 0


def _load(args: argparse.Namespace) -> int:
    paths = load.Paths(args.work_dir, args.programs, args.copybooks)
    with db.connect("load") as conn:
        closing = load.load(conn, args.date, paths)
    print(f"{args.date} loaded: {closing.count} accounts, closing balance {closing.balance}")
    return 0


def _json(value: object) -> str:
    if isinstance(value, Decimal):
        return format(value, "f")
    raise TypeError(type(value))
