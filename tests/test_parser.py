import re
from pathlib import Path

import pytest

from bankmod.copybook import CopybookError, parse, parse_file

COPYBOOKS = Path(__file__).parent.parent / "legacy" / "copybooks"


def layout(*lines):
    return parse("".join(f"       {line}\n" for line in ("01  REC.", *lines)))


def test_every_legacy_copybook_has_the_length_in_its_comment():
    lengths = {}
    for path in sorted(COPYBOOKS.glob("*.cpy")):
        documented = re.search(r"Length: (\d+) bytes", path.read_text())
        assert documented, path.name
        lengths[path.stem] = parse_file(path).length
        assert lengths[path.stem] == int(documented[1]), path.name
    assert lengths.items() >= {"ACCTIN": 77, "ACCTREC": 75, "TXNREC": 53, "REJREC": 97}.items()


def test_acctrec_offsets():
    fields = {f.name: (f.offset, f.length) for f in parse_file(COPYBOOKS / "ACCTREC.cpy").walk()}
    assert fields["ACCT-ID"] == (0, 10)
    assert fields["ACCT-BALANCE"] == (46, 8)
    assert fields["ACCT-INT-RATE"] == (54, 4)
    assert fields["ACCT-LAST-TXN-DATE"] == (66, 8)


def test_conditions():
    record = parse_file(COPYBOOKS / "TXNREC.cpy")
    valid = record.find("TXN-TYPE").conditions[-1]
    assert valid.name == "TXN-TYPE-VALID"
    assert valid.values == (("D", "D"), ("W", "W"), ("F", "F"))
    ranges = layout("05 A PIC 9.", '88 LOW VALUES ARE 0 THRU 4, 7.', '88 DOT VALUE "a. b".')
    assert [c.values for c in ranges.find("A").conditions] == [
        (("0", "4"), ("7", "7")),
        (("a. b", "a. b"),),
    ]


def test_redefines_takes_no_space_unless_it_is_longer():
    record = layout(
        "05 A PIC X(4).", "05 B REDEFINES A PIC 9(4).", "05 C PIC X.",
        "05 D REDEFINES C PIC X(3).", "05 E PIC X.",
    )
    assert [(f.name, f.offset) for f in record.children] == [
        ("A", 0), ("B", 0), ("C", 4), ("D", 4), ("E", 7),
    ]
    assert record.length == 8


def test_occurs_group():
    record = layout("05 T OCCURS 3 TIMES.", "10 A PIC X(2).", "10 B PIC 9.", "05 Z PIC X.")
    assert (record.find("T").length, record.find("Z").offset, record.length) == (3, 9, 10)


def test_usage_and_sign_of_a_group_apply_to_its_fields():
    record = layout("05 G COMP-3.", "10 A PIC S9(5).", "05 H SIGN LEADING SEPARATE.",
                    "10 B PIC S9(5).", "05 C PIC S9(5).")
    assert [record.find(n).length for n in "ABC"] == [3, 6, 5]


def test_only_columns_8_to_72_are_code():
    source = "000100 01  REC." + " " * 57 + "IGNORED\n      * 05 NO PIC X.\n           05 A PIC X.\n"
    assert parse(source).length == 1


@pytest.mark.parametrize(
    "line",
    [
        "05 A PIC S9(4) COMP.", "05 A PIC ZZ9.", "05 A PIC 9(4)P.", "05 A PIC X COMP-3.",
        "05 A PIC X OCCURS 1 TO 5 TIMES DEPENDING ON N.", "05 A PIC X SYNC.", "05 A.",
        "05 A REDEFINES B PIC X.", "05 A PIC X", "66 A RENAMES B.", "05 A PIC S.",
        "05 A PIC 9(32).",
    ],
)
def test_what_is_not_supported_is_refused(line):
    with pytest.raises(CopybookError):
        layout(line)
