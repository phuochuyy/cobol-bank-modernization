import os
import shutil
import subprocess
from decimal import Decimal
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from bankmod.copybook import DecodeError, decode_record, encode_record, parse, parse_file
from bankmod.copybook.codec import decode_field, encode_field

ROOT = Path(__file__).parent.parent
COPYBOOKS = ROOT / "legacy" / "copybooks"
NUMREC = parse_file(ROOT / "tests" / "cobol" / "NUMREC.cpy")


def field(clause):
    return parse(f"       01  F {clause}.\n")


PACKED = field("PIC S9(13)V99 COMP-3")


@pytest.mark.parametrize(
    ("raw", "value"),
    [
        ("00 00 00 00 00 12 34 5c", "123.45"),
        ("00 00 00 00 00 12 34 5d", "-123.45"),
        ("00 00 00 00 00 00 00 0c", "0.00"),
        ("00 00 00 00 00 00 00 0d", "0.00"),  # a negative zero is zero
        ("99 99 99 99 99 99 99 9c", "9999999999999.99"),
        ("99 99 99 99 99 99 99 9d", "-9999999999999.99"),
        ("00 00 00 00 00 00 00 1f", "0.01"),
    ],
)
def test_comp3(raw, value):
    decoded = decode_field(PACKED, bytes.fromhex(raw))
    assert str(decoded) == value


@pytest.mark.parametrize("raw", ["00 00 00 00 00 12 34 56", "00 00 00 00 00 1a 34 5c", "40 " * 8])
def test_comp3_invalid(raw):
    with pytest.raises(DecodeError):
        decode_field(PACKED, bytes.fromhex(raw))


def test_comp3_even_digits_must_leave_the_first_half_byte_empty():
    item = field("PIC S9(4) COMP-3")
    assert decode_field(item, bytes.fromhex("01234c")) == 1234
    with pytest.raises(DecodeError):
        decode_field(item, bytes.fromhex("91234c"))


def test_comp3_unsigned_must_not_have_a_negative_sign():
    item = field("PIC 9(3) COMP-3")
    assert decode_field(item, bytes.fromhex("123f")) == 123
    assert decode_field(item, bytes.fromhex("123c")) == 123
    with pytest.raises(DecodeError, match="negative sign"):
        decode_field(item, bytes.fromhex("123d"))


def test_ebcdic():
    # Bytes from the code page 037 table, not produced by the codec
    assert decode_field(field("PIC X(5)"), bytes.fromhex("c8 d5 f0 f1 40"), "ebcdic") == "HN01"
    signed = field("PIC S9(3)V99")
    assert str(decode_field(signed, bytes.fromhex("f0 f1 f2 f3 d4"), "ebcdic")) == "-12.34"
    assert str(decode_field(signed, bytes.fromhex("f0 f1 f2 f3 c4"), "ebcdic")) == "12.34"
    separate = field("PIC S9(2) SIGN LEADING SEPARATE")
    assert decode_field(separate, bytes.fromhex("60 f1 f2"), "ebcdic") == -12
    with pytest.raises(DecodeError):
        decode_field(field("PIC 9(2)"), b"12", "ebcdic")


def test_ascii_signs_translated_from_ebcdic():
    signed = field("PIC S9(3)")
    assert decode_field(signed, b"12}") == -120
    assert decode_field(signed, b"12C") == 123


def test_amount_that_is_not_numeric():
    layout = parse_file(COPYBOOKS / "TXNREC.cpy")
    record = b"T261214001031000000002D00000ABC0000020261214101112ATM"
    with pytest.raises(DecodeError, match="TXN-AMOUNT: not numeric"):
        decode_record(layout, record)
    errors = []
    values = decode_record(layout, record, on_error=errors.append)
    assert values["TXN-AMOUNT"] is None
    assert values["TXN-AMOUNT-X"] == "00000ABC00000"  # the REDEFINES still shows the bytes
    assert len(errors) == 1


def test_nested_occurs():
    layout = parse(
        "       01 R.\n           05 T OCCURS 2.\n               10 A PIC X.\n"
        "               10 B PIC 9 OCCURS 2.\n"
    )
    values = {"T": [{"A": "x", "B": [1, 2]}, {"A": "y", "B": [3, 4]}]}
    assert encode_record(layout, values) == b"x12y34"
    assert decode_record(layout, b"x12y34") == values


@pytest.mark.parametrize("value", ["100", "0.001", "-1", "NaN"])
def test_a_value_that_does_not_fit_is_refused(value):
    with pytest.raises(ValueError):
        encode_field(field("PIC 9(2)V99"), Decimal(value))


def test_float_is_refused():
    with pytest.raises(TypeError):
        encode_field(PACKED, 0.1)


@given(
    cents=st.integers(-(10**9 - 1), 10**9 - 1),
    encoding=st.sampled_from(["ascii", "ebcdic"]),
)
def test_round_trip(cents, encoding):
    value = Decimal(cents).scaleb(-2)
    values = {f.name: abs(value) if "UNSIGNED" in f.name else value for f in NUMREC.children}
    values["NUM-TABLE"] = [value, Decimal(0), -value]
    assert decode_record(NUMREC, encode_record(NUMREC, values, encoding), encoding) == values


# ---- GnuCOBOL decides ------------------------------------------------
NUMBERS = [0, 1, -1, 9, -9, 10, -10, 12345, -12345, 999999999, -999999999]
NUMBERS += [sign * (10**8 + d) for sign in (1, -1) for d in range(10)]  # every last digit


@pytest.fixture(scope="session")
def cobol_output(tmp_path_factory):
    if not shutil.which("cobc"):
        if os.environ.get("CI"):
            pytest.fail("CI must run the tests against GnuCOBOL")
        pytest.skip("GnuCOBOL is not installed")
    work = tmp_path_factory.mktemp("cobol")
    source = ROOT / "tests" / "cobol"
    subprocess.run(
        ["cobc", "-x", "-I", source, "-I", COPYBOOKS, "-o", work / "codecref",
         source / "CODECREF.cbl"],
        check=True, cwd=work, capture_output=True,
    )
    (work / "numin").write_text("".join(f"{n:+010d}\n" for n in NUMBERS))
    env = os.environ | {f"DD_{n}": str(work / n.lower()) for n in ("NUMIN", "NUMOUT", "ACCTOUT")}
    subprocess.run([work / "codecref"], check=True, env=env, capture_output=True)
    return work


def records(path, length):
    data = path.read_bytes()
    assert len(data) == length * len(NUMBERS)
    return [data[i : i + length] for i in range(0, len(data), length)]


def test_every_format_as_written_by_cobol(cobol_output):
    for cents, record in zip(NUMBERS, records(cobol_output / "numout", NUMREC.length), strict=True):
        value = Decimal(cents).scaleb(-2)
        values = decode_record(NUMREC, record)
        assert values.pop("NUM-TABLE") == [value, 0, value]
        for name, decoded in values.items():
            assert decoded == (abs(value) if "UNSIGNED" in name else value), name
        assert encode_record(NUMREC, decode_record(NUMREC, record)) == record


def test_account_record_as_written_by_cobol(cobol_output):
    layout = parse_file(COPYBOOKS / "ACCTREC.cpy")
    for cents, record in zip(NUMBERS, records(cobol_output / "acctout", 75), strict=True):
        assert decode_record(layout, record) == {
            "ACCT-ID": "1000000001", "ACCT-BRANCH": "HN01", "ACCT-NAME": "NGUYEN VAN AN",
            "ACCT-TYPE": "S", "ACCT-STATUS": "A", "ACCT-BALANCE": Decimal(cents).scaleb(-2),
            "ACCT-INT-RATE": Decimal("3.5"), "ACCT-OPEN-DATE": 20200131, "ACCT-LAST-TXN-DATE": 0,
        }
        assert encode_record(layout, decode_record(layout, record)) == record
