"""Load the state at the close of a business day into PostgreSQL (milestone M2).

The new snapshot is built next to the current one, compared with what the batch recorded, and
becomes the current one in a single short transaction. A load that fails or is killed before that
leaves rows that no reader sees, and the next load removes them.
"""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg

from bankmod.copybook import DecodeError, decode_record, files, parse_file

_LOCK = 0x62616E6B  # any number, the same for every load
_LOCK_TIMEOUT = "10s"  # the server needs a moment to notice that a killed load is gone


class LoadError(ValueError):
    """The files of the batch do not fit together, or do not fit the database."""


@dataclass(frozen=True)
class Paths:
    work: Path  # WORK_DIR of run-eod.sh
    programs: Path  # where acctunld is
    copybooks: Path


@dataclass(frozen=True)
class Closing:
    count: int
    balance: Decimal
    processed: bool  # False for the day the master was loaded: it has balances, but no journal


def load(conn: psycopg.Connection, day: date, paths: Paths) -> Closing:
    conn.execute("select set_config('lock_timeout', %s, false)", [_LOCK_TIMEOUT])
    try:
        conn.execute("select pg_advisory_lock(%s)", [_LOCK])
    except psycopg.errors.LockNotAvailable:
        raise LoadError("another load is running") from None
    conn.execute("reset lock_timeout")
    try:
        return _load(conn, day, paths)
    finally:
        if not conn.broken:
            conn.execute("select pg_advisory_unlock(%s)", [_LOCK])


def _load(conn: psycopg.Connection, day: date, paths: Paths) -> Closing:
    current = conn.execute("select business_date from snapshot where state = 'CURRENT'").fetchone()
    if current and current[0] > day:
        raise LoadError(f"the database is already at {current[0]}, a later day than {day}")
    if current and current[0] < day - timedelta(days=1):
        _warn(f"no snapshot between {current[0]} and {day}: those movements are missing")

    history = _read_history(paths)
    closing = _closing(history, day)
    unload = _unload(paths)

    conn.execute("delete from snapshot where state = 'LOADING'")
    snapshot = conn.execute(
        "insert into snapshot (business_date, state, closing_count, closing_balance)"
        " values (%s, 'LOADING', %s, %s) returning snapshot_id",
        [day, closing.count, closing.balance],
    ).fetchone()[0]
    _copy(conn, snapshot, "account", _accounts(unload, paths))
    if closing.processed:
        _copy(conn, snapshot, "journal", _journal(day, paths))

    _verify(conn, snapshot, closing)
    # The batch must not have started again while its files were read
    if _read_history(paths) != history:
        raise LoadError("DAYCTL changed during the load: the batch is running")
    with conn.transaction():
        conn.execute(
            "delete from snapshot where business_date = %s and state <> 'LOADING'", [day]
        )
        conn.execute("update snapshot set state = 'HISTORY' where state = 'CURRENT'")
        conn.execute("update snapshot set state = 'CURRENT' where snapshot_id = %s", [snapshot])
    return closing


# ---- What the batch says ---------------------------------------------
def _read_history(paths: Paths) -> list[dict[str, Any]]:
    layout = parse_file(paths.copybooks / "DAYREC.cpy")
    with (paths.work / "dayctl.txt").open("rb") as file:
        return [decode_record(layout, r) for r in files.read_records(file, layout.length, "lines")]


def _closing(history: list[dict[str, Any]], day: date) -> Closing:
    """The closing record of the day, which must be the last record: the master has no older state."""
    if not history:
        raise LoadError("DAYCTL is empty")
    last = history[-1]
    if last["DAY-DATE"] != _number(day) or last["DAY-STATUS"] != "C":
        state = "closed" if last["DAY-STATUS"] == "C" else "open"
        raise LoadError(f"{day} cannot be loaded: the last day in DAYCTL is {last['DAY-DATE']},"
                        f" {state}")
    return Closing(
        count=int(last["DAY-ACCT-COUNT"]),
        balance=last["DAY-BALANCE"],
        processed=any(
            r["DAY-DATE"] == last["DAY-DATE"] and r["DAY-STATUS"] == "O" for r in history
        ),
    )


def _unload(paths: Paths) -> Path:
    target = paths.work / "acctunld.dat"
    program = paths.programs / "acctunld"
    if not program.exists():
        raise LoadError(f"{program} does not exist: build it with make")
    env = os.environ | {
        "DD_ACCTMAST": str(paths.work / "acctmast.dat"),
        "DD_ACCTOUT": str(target),
    }
    done = subprocess.run(
        [program], env=env, capture_output=True, text=True, errors="replace", check=False
    )
    if done.returncode:
        raise LoadError(f"ACCTUNLD ended with {done.returncode}: {done.stdout.strip()}"
                        f" {done.stderr.strip()}")
    return target


def _accounts(unload: Path, paths: Paths) -> Iterator[tuple]:
    layout = parse_file(paths.copybooks / "ACCTREC.cpy")
    with unload.open("rb") as file:
        for record in files.read_records(file, layout.length, files.FIXED):
            r = decode_record(layout, record)
            yield (
                r["ACCT-ID"], r["ACCT-BRANCH"], r["ACCT-NAME"], r["ACCT-TYPE"], r["ACCT-STATUS"],
                r["ACCT-BALANCE"], r["ACCT-INT-RATE"],
                _date(r["ACCT-OPEN-DATE"]), _date(r["ACCT-LAST-TXN-DATE"]),
            )


def _journal(day: date, paths: Paths) -> Iterator[tuple]:
    """The archived journal: the next night overwrites the one in the work directory."""
    layout = parse_file(paths.copybooks / "JRNREC.cpy")

    def only_the_time(error: DecodeError) -> None:
        # The batch posts a transaction with any time, so this must not stop the load
        if error.name != "JRN-TIME":
            raise error

    with (paths.work / "archive" / f"{day:%Y%m%d}" / "journal.dat").open("rb") as file:
        for seq, record in enumerate(files.read_records(file, layout.length, files.LINES), 1):
            r = decode_record(layout, record, on_error=only_the_time)
            if r["JRN-DATE"] != _number(day):
                raise LoadError(f"journal record {seq} is of {r['JRN-DATE']}, not of {day}")
            yield (
                seq, r["JRN-TXN-ID"], r["JRN-ACCT-ID"], r["JRN-BRANCH"], r["JRN-TYPE"],
                r["JRN-AMOUNT"], r["JRN-BALANCE-BEFORE"], r["JRN-BALANCE-AFTER"],
                _time(r["JRN-TIME"]),
            )


def _number(day: date) -> int:
    return int(f"{day:%Y%m%d}")


def _date(value: Decimal) -> date | None:
    return _calendar(f"{value:08}", "%Y%m%d", datetime.date)


def _time(value: Decimal | None) -> time | None:
    return None if value is None else _calendar(f"{value:06}", "%H%M%S", datetime.time)


def _calendar(text: str, form: str, part: Callable[[datetime], Any]) -> Any:
    try:
        return part(datetime.strptime(text, form))
    except ValueError:
        return None


# ---- What the database holds -----------------------------------------
_COLUMNS = {
    "account": "account_id, branch, name, type, status, balance, interest_rate, open_date,"
               " last_txn_date",
    "journal": "seq, txn_id, account_id, branch, type, amount, balance_before, balance_after,"
               " txn_time",
}


def _copy(conn: psycopg.Connection, snapshot: int, table: str, rows: Iterator[tuple]) -> None:
    with (
        conn.cursor() as cursor,
        cursor.copy(f"copy {table} (snapshot_id, {_COLUMNS[table]}) from stdin") as copy,
    ):
        for row in rows:
            copy.write_row((snapshot, *row))


def _verify(conn: psycopg.Connection, snapshot: int, closing: Closing) -> None:
    """Compare the rows, as they are stored, with what the batch recorded."""
    count, balance = conn.execute(
        "select count(*), coalesce(sum(balance), 0) from account where snapshot_id = %s", [snapshot]
    ).fetchone()
    if (count, balance) != (closing.count, closing.balance):
        raise LoadError(f"the master has {count} accounts with {balance}, but the day was closed"
                        f" with {closing.count} accounts and {closing.balance}")
    # The last movement of an account leaves the balance it has now. This finds a journal that is
    # cut off or belongs to another run.
    wrong = conn.execute(
        """
        select j.account_id, j.balance_after, a.balance
          from (select distinct on (account_id) account_id, balance_after
                  from journal where snapshot_id = %(id)s
                 order by account_id, seq desc) j
          left join account a on a.snapshot_id = %(id)s and a.account_id = j.account_id
         where a.balance is distinct from j.balance_after
         order by j.account_id limit 1
        """,
        {"id": snapshot},
    ).fetchone()
    if wrong:
        raise LoadError(f"account {wrong[0]}: the journal ends with {wrong[1]},"
                        f" the master has {wrong[2]}")


def _warn(message: str) -> None:
    print(f"bankmod: warning: {message}", file=sys.stderr)
