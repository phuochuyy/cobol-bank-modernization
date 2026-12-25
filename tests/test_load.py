import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from datetime import date
from decimal import Decimal

import psycopg
import pytest
from conftest import DAYS, ROOT

from bankmod.cli import main
from bankmod.load import _date, _time

OPENING, FIRST, SECOND = DAYS


def options(work, programs=ROOT / "bin"):
    return ["--work-dir", str(work), "--programs", str(programs),
            "--copybooks", str(ROOT / "legacy" / "copybooks")]


def load(work, day, **kwargs):
    return main(["load", day, *options(work, **kwargs)])


def closing(work):
    """Count and balance of the last DAYCTL record, cut by column."""
    line = (work / "dayctl.txt").read_text().splitlines()[-1]
    return int(line[9:18]), Decimal(line[18:]) / 100


@pytest.fixture
def reader(database):
    with psycopg.connect(database, autocommit=True) as conn:
        yield conn


def state(reader):
    """All that a reader can see, in a fixed order."""
    return (
        reader.execute("select * from current_account order by account_id").fetchall(),
        reader.execute("select * from posted_journal order by business_date, seq").fetchall(),
    )


def total(reader):
    return reader.execute("select count(*), sum(balance) from current_account").fetchone()


@pytest.fixture
def work(nights, tmp_path):
    """A copy of the work directory of the first night, for tests that damage it."""
    return shutil.copytree(nights[FIRST], tmp_path / "work")


# ---- The rows --------------------------------------------------------
def test_the_accounts_are_those_of_the_master(nights, database, reader, tmp_path):
    assert load(nights[FIRST], FIRST) == 0
    # ACCTDUMP of project 1 writes the same master as text: cut it by column
    dump = tmp_path / "dump.txt"
    subprocess.run([ROOT / "legacy" / "bin" / "acctdump"], check=True, capture_output=True,
                   env=os.environ | {"DD_ACCTMAST": str(nights[FIRST] / "acctmast.dat"),
                                     "DD_ACCTOUT": str(dump)})
    expected = [
        (r[:10], r[10:14], r[14:44].rstrip(), r[44], r[45], Decimal(r[46:62]) / 100,
         Decimal(r[62:69]) / 10000, date.fromisoformat(r[69:77]))
        for r in dump.read_text().splitlines()
    ]
    assert len(expected) == 20
    assert reader.execute(
        "select account_id, branch, name, type, status, balance, interest_rate, open_date"
        " from current_account order by account_id"
    ).fetchall() == expected
    # The field that ACCTDUMP leaves out: interest does not count as a transaction
    moved = reader.execute("select distinct account_id from posted_journal where type <> 'I'")
    used = reader.execute("select account_id from current_account where last_txn_date = %s",
                          [date.fromisoformat(FIRST)])
    assert {r[0] for r in used} == {r[0] for r in moved} != set()


def test_the_journal_has_every_line_of_every_day(nights, database, reader):
    for day in DAYS:
        assert load(nights[day], day) == 0
    lines = [
        (date.fromisoformat(day), number, line[:12].rstrip(), line[12:22], line[26],
         Decimal(line[27:40]) / 100, Decimal(line[56:72]) / 100)
        for day in DAYS[1:]
        for number, line in enumerate(
            (nights[day] / "archive" / day / "journal.dat").read_text().splitlines(), 1)
    ]
    assert len(lines) > 100
    assert reader.execute(
        "select business_date, seq, txn_id, account_id, type, amount, balance_after"
        " from posted_journal order by business_date, seq"
    ).fetchall() == lines


def test_a_transaction_at_an_impossible_time_is_loaded_without_it(nights, database, reader):
    assert load(nights[SECOND], SECOND) == 0
    assert reader.execute(
        "select amount, txn_time from posted_journal where type = 'D'"
    ).fetchall() == [(Decimal("100.00"), None)]


def test_dates_and_times():
    assert _date(Decimal(20280229)) == date(2028, 2, 29)
    assert _date(Decimal(0)) is _date(Decimal(20270229)) is None
    assert str(_time(Decimal(90501))) == "09:05:01"
    assert str(_time(Decimal(0))) == "00:00:00"
    assert _time(Decimal(240000)) is _time(None) is None


def test_loading_twice_gives_the_same_rows(nights, database, reader):
    for day in (OPENING, FIRST):
        assert load(nights[day], day) == 0
    once = state(reader)
    assert load(nights[FIRST], FIRST) == 0
    assert state(reader) == once
    # and leaves nothing behind
    assert reader.execute("select state, count(*) from snapshot group by 1 order by 1").fetchall() \
        == [("CURRENT", 1), ("HISTORY", 1)]
    assert reader.execute("select count(*) from account").fetchone() == (40,)


# ---- Readers during a load -------------------------------------------
def test_a_polling_reader_sees_one_day_or_the_other(nights, database):
    assert load(nights[OPENING], OPENING) == 0
    seen, stop = [], threading.Event()

    def poll():
        with psycopg.connect(database, autocommit=True) as conn:
            while not stop.is_set():
                seen.append(total(conn))

    thread = threading.Thread(target=poll)
    thread.start()
    try:
        for day in (FIRST, FIRST, FIRST, SECOND, SECOND, SECOND):
            before = len(seen)
            assert load(nights[day], day) == 0
            while len(seen) < before + 5 and thread.is_alive():
                time.sleep(0.001)
    finally:
        stop.set()
        thread.join()
    changes = [t for i, t in enumerate(seen) if i == 0 or t != seen[i - 1]]
    assert changes == [closing(nights[day]) for day in DAYS]


# Where a load is stopped: a lock of the test that the next statement of the load has to wait for.
# It does not hinder readers.
STOPS = {
    "at the start": "lock table snapshot in share mode",
    "before the accounts": "lock table account in share mode",
    "before the journal": "lock table journal in share mode",
    "in the switch": "select 1 from snapshot where state = 'CURRENT' for update",
}


@pytest.mark.parametrize("day", [FIRST, SECOND], ids=["the same day again", "the next day"])
@pytest.mark.parametrize("stop", STOPS.values(), ids=STOPS)
def test_a_killed_load_changes_nothing(nights, database, reader, stop, day):
    assert load(nights[FIRST], FIRST) == 0
    before = state(reader)
    with psycopg.connect(database) as blocker:
        blocker.execute(stop)
        process = subprocess.Popen(
            [sys.executable, "-m", "bankmod", "load", day, *options(nights[day])])
        try:
            deadline = time.monotonic() + 20
            while not reader.execute(
                "select 1 from pg_stat_activity where application_name = 'bankmod load'"
                " and datname = current_database() and wait_event_type = 'Lock'"
            ).fetchone():
                assert process.poll() is None and time.monotonic() < deadline
                time.sleep(0.01)
            assert state(reader) == before  # while the load is running
        finally:
            process.kill()
            process.wait()
    assert process.returncode == -signal.SIGKILL
    assert state(reader) == before
    # The next load does not need any help
    assert load(nights[day], day) == 0
    assert total(reader) == closing(nights[day])
    assert reader.execute("select count(*) from snapshot where state = 'LOADING'").fetchone() == (0,)


# ---- Loads that must be refused --------------------------------------
def cut_journal(work):
    path = work / "archive" / FIRST / "journal.dat"
    path.write_text("".join(path.read_text().splitlines(keepends=True)[:-1]))


def journal_of_another_day(work):
    path = work / "archive" / FIRST / "journal.dat"
    path.write_text(path.read_text().replace(FIRST, OPENING))


def no_journal(work):
    (work / "archive" / FIRST / "journal.dat").unlink()


def day_opened_again(work):
    with (work / "dayctl.txt").open("a") as file:
        file.write(f"{FIRST}O000000020+00000005854749269\n")


def damaged_history(work):
    with (work / "dayctl.txt").open("a") as file:
        file.write(f"{FIRST}C0000")


def one_cent_missing(work):
    path = work / "dayctl.txt"
    _, balance = closing(work)
    lines = path.read_text().splitlines()
    lines[-1] = f"{lines[-1][:18]}{int(balance * 100) - 1:+018d}"
    path.write_text("\n".join(lines) + "\n")


def no_master(work):
    (work / "acctmast.dat").unlink()


@pytest.mark.parametrize(
    ("damage", "message"),
    [
        (cut_journal, "the journal ends with"),
        (journal_of_another_day, "journal record 1 is of 20261213"),
        (no_journal, "journal.dat"),
        (day_opened_again, "20261214, open"),
        (damaged_history, "DAY-ACCT-COUNT"),
        (one_cent_missing, "but the day was closed with 20 accounts"),
        (no_master, "ACCTUNLD ended with 12"),
    ],
)
def test_a_load_that_does_not_fit_changes_nothing(
    nights, database, reader, work, capsys, damage, message
):
    assert load(nights[OPENING], OPENING) == 0
    before = state(reader)
    damage(work)
    assert load(work, FIRST) == 1
    assert message in capsys.readouterr().err
    assert state(reader) == before
    assert load(nights[FIRST], FIRST) == 0


def test_the_master_of_another_day_is_refused(nights, database, reader, work, capsys):
    shutil.copy(nights[OPENING] / "acctmast.dat", work / "acctmast.dat")
    assert load(work, FIRST) == 1
    assert "the master has 20 accounts with" in capsys.readouterr().err
    assert state(reader) == ([], [])


@pytest.fixture
def fake_program(tmp_path):
    def write(script):
        path = tmp_path / "programs" / "acctunld"
        path.parent.mkdir()
        path.write_text(f"#!/bin/bash\n{script}\n")
        path.chmod(0o755)
        return path.parent
    return write


def test_an_unload_on_a_full_disk(database, reader, work, fake_program, capsys):
    programs = fake_program(f'trap "" XFSZ; ulimit -f 1; "{ROOT}/bin/acctunld" | cat;'
                            ' exit "${PIPESTATUS[0]}"')
    assert load(work, FIRST, programs=programs) == 1
    assert "WRITE ACCTOUT    failed, FILE STATUS 30" in capsys.readouterr().err
    assert state(reader) == ([], [])


def test_an_unload_that_lost_records_silently(database, reader, work, fake_program, capsys):
    programs = fake_program(f'"{ROOT}/bin/acctunld" && truncate -s 750 "$DD_ACCTOUT"')
    assert load(work, FIRST, programs=programs) == 1
    assert "the master has 10 accounts" in capsys.readouterr().err
    assert state(reader) == ([], [])


def test_a_batch_that_starts_during_the_load_is_noticed(
    database, reader, work, fake_program, capsys
):
    programs = fake_program(
        f'"{ROOT}/bin/acctunld" && echo "{SECOND}O000000020+00000005854749269"'
        f' >> "{work}/dayctl.txt"')
    assert load(work, FIRST, programs=programs) == 1
    assert "the batch is running" in capsys.readouterr().err
    assert state(reader) == ([], [])


def test_the_order_of_the_days(nights, database, reader, capsys):
    assert load(nights[OPENING], OPENING) == 0
    assert load(nights[SECOND], SECOND) == 0
    assert "no snapshot between 2026-12-13 and 2026-12-15" in capsys.readouterr().err
    assert load(nights[FIRST], FIRST) == 1
    assert "already at 2026-12-15" in capsys.readouterr().err
    assert total(reader) == closing(nights[SECOND])


def test_only_one_load_at_a_time(nights, database, reader, monkeypatch, capsys):
    monkeypatch.setattr("bankmod.load._LOCK_TIMEOUT", "50ms")
    reader.execute("select pg_advisory_lock(%s)", [0x62616E6B])
    assert load(nights[FIRST], FIRST) == 1
    assert "another load is running" in capsys.readouterr().err


@pytest.mark.parametrize("text", ["2026-12-14", "2026121", "20261301", ""])
def test_a_bad_date_is_refused(text):
    with pytest.raises(SystemExit):
        main(["load", text])


def test_db_init_can_be_repeated(nights, database, reader):
    assert load(nights[FIRST], FIRST) == 0
    before = state(reader)
    assert main(["db", "init"]) == 0
    assert state(reader) == before


def test_without_a_database(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://bank:s3cret@127.0.0.1:1/none")
    assert main(["db", "init"]) == 1
    assert "s3cret" not in capsys.readouterr().err
