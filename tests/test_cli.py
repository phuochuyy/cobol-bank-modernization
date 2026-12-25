import json
from decimal import Decimal
from pathlib import Path

from bankmod.cli import main
from bankmod.copybook import decode_record, encode_record, parse_file

LEGACY = Path(__file__).parent.parent / "legacy"


def convert(tmp_path, copybook, source, *options):
    out = tmp_path / "out.jsonl"
    rc = main(["convert", "--copybook", str(LEGACY / "copybooks" / copybook), "--in", str(source),
               "--out", str(out), *options])
    return rc, [json.loads(line) for line in out.read_text().splitlines()] if rc == 0 else []


def test_show(capsys):
    assert main(["copybook", "show", str(LEGACY / "copybooks" / "ACCTREC.cpy")]) == 0
    out = capsys.readouterr().out
    assert "05 ACCT-BALANCE                      46      8  comp-3   S9(13)V99" in out
    assert "88 ACCT-ACTIVE = A" in out
    assert out.endswith("record length 75\n")


def test_convert_the_sample_accounts(tmp_path):
    source = LEGACY / "data" / "accounts.txt"
    rc, rows = convert(tmp_path, "ACCTIN.cpy", source)
    assert (rc, len(rows)) == (0, 20)
    # The balance is a string with its decimals. The total is cut from the file by column here.
    total = sum(int(line[46:62]) for line in source.read_text().splitlines())
    assert sum(Decimal(row["ACCTIN-BALANCE"]) for row in rows) == Decimal(total) / 100


def test_convert_ebcdic_gives_the_same_rows(tmp_path):
    layout = parse_file(LEGACY / "copybooks" / "ACCTIN.cpy")
    source = LEGACY / "data" / "accounts.txt"
    ebcdic = tmp_path / "accounts.ebc"
    ebcdic.write_bytes(b"".join(
        encode_record(layout, decode_record(layout, line.ljust(77)), "ebcdic")
        for line in source.read_bytes().splitlines()
    ))
    assert convert(tmp_path, "ACCTIN.cpy", ebcdic, "--encoding", "ebcdic") == convert(
        tmp_path, "ACCTIN.cpy", source
    )


def test_convert_a_file_with_a_bad_amount(tmp_path, capsys):
    source = LEGACY / "data" / "transactions.txt"
    assert convert(tmp_path, "TXNREC.cpy", source)[0] == 1
    assert "TXN-AMOUNT: not numeric" in capsys.readouterr().err
    assert not (tmp_path / "out.jsonl").exists()
    rc, rows = convert(tmp_path, "TXNREC.cpy", source, "--bad-fields", "null")
    assert (rc, len(rows)) == (0, 109)
    assert [r["TXN-AMOUNT-X"] for r in rows if r["TXN-AMOUNT"] is None] == ["00000ABC00000"]


def test_convert_refuses_a_truncated_file_and_packed_lines(tmp_path, capsys):
    short = tmp_path / "short"
    short.write_bytes(b" " * 100)
    assert convert(tmp_path, "ACCTREC.cpy", short, "--format", "fixed")[0] == 1
    assert convert(tmp_path, "ACCTREC.cpy", short)[0] == 1
    assert "use --format fixed" in capsys.readouterr().err
