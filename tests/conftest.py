"""What the tests need from outside: GnuCOBOL, the nights of the batch, and PostgreSQL."""

import os
import shutil
import subprocess
import time
import uuid
from pathlib import Path

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from bankmod import db as bankmod_db

ROOT = Path(__file__).parent.parent
DAYS = ("20261213", "20261214", "20261215")  # the opening balances and two nights


def missing(what):
    if os.environ.get("CI"):
        pytest.fail(f"CI must run the tests with {what}")
    pytest.skip(f"{what} is not available")


@pytest.fixture(scope="session")
def cobc():
    if not shutil.which("cobc"):
        missing("GnuCOBOL")


@pytest.fixture(scope="session")
def nights(cobc, tmp_path_factory):
    """The work directory of the batch as it was after each day: {day: path}."""
    subprocess.run(["make", "-j4"], cwd=ROOT, check=True, capture_output=True)
    root = tmp_path_factory.mktemp("nights")
    work, data = root / "work", root / "data"
    data.mkdir()
    env = os.environ | {"WORK_DIR": str(work)}
    scripts = ROOT / "legacy" / "scripts"

    subprocess.run([scripts / "init-master.sh", DAYS[0]], env=env, check=True, capture_output=True)
    shutil.copytree(work, root / DAYS[0])
    # The first night posts the sample day, the second one a deposit at an impossible time
    transactions = {
        DAYS[1]: (ROOT / "legacy" / "data" / "transactions.txt").read_text(),
        DAYS[2]: f"T261215000011000000001D0000000010000{DAYS[2]}999999ATM\n",
    }
    for day, text in transactions.items():
        (data / "transactions.txt").write_text(text)
        done = subprocess.run([scripts / "run-eod.sh", day], env=env | {"DATA_DIR": str(data)},
                              capture_output=True, text=True, check=False)
        assert done.returncode in (0, 4), done.stdout + done.stderr
        shutil.copytree(work, root / day)
    return {day: root / day for day in DAYS}


@pytest.fixture(scope="session")
def postgres():
    """The server in TEST_DATABASE_URL, or a container that lives as long as the tests."""
    if url := os.environ.get("TEST_DATABASE_URL"):
        yield url
        return
    if not shutil.which("docker"):
        missing("TEST_DATABASE_URL or Docker")
    started = subprocess.run(
        ["docker", "run", "--rm", "-d", "-p", "127.0.0.1::5432", "--tmpfs",
         "/var/lib/postgresql/data", "-e", "POSTGRES_PASSWORD=test", "postgres:17-alpine",
         "-c", "fsync=off"],
        capture_output=True, text=True, check=False,
    )
    if started.returncode:
        missing(f"a PostgreSQL container ({started.stderr.strip()})")
    container = started.stdout.strip()
    try:
        address = subprocess.run(["docker", "port", container, "5432"], capture_output=True,
                                 text=True, check=True).stdout.split()[0]
        url = f"postgresql://postgres:test@{address}/postgres"
        for _ in range(150):
            try:
                psycopg.connect(url, connect_timeout=2).close()
                break
            except psycopg.OperationalError:
                time.sleep(0.2)
        yield url
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)


@pytest.fixture
def database(postgres, monkeypatch):
    """A new database with the schema; DATABASE_URL points to it."""
    name = f"test_{uuid.uuid4().hex}"
    url = make_conninfo(postgres, dbname=name)
    with psycopg.connect(postgres, autocommit=True) as admin:
        admin.execute(f"create database {name}")
        monkeypatch.setenv("DATABASE_URL", url)
        with psycopg.connect(url, autocommit=True) as conn:
            bankmod_db.init(conn)
        yield url
        admin.execute(f"drop database {name} with (force)")
