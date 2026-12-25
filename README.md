# cobol-bank-modernization

Modernizing a COBOL bank batch system without changing a single number.

Status: early stage. The copybook parser (M1) and the PostgreSQL read model (M2) are done; the milestones are in [docs/PLAN.md](docs/PLAN.md).

The legacy system is [cobol-bank-batch](https://github.com/phuochuyy/cobol-bank-batch), an end-of-day bank batch in COBOL, included here as the `legacy/` submodule.

## Features

Done:

- Copybook parser and record codec: offsets and lengths from the COBOL source, `COMP-3`, signs and EBCDIC decoded to exact `Decimal` values. The tests compare it with records that GnuCOBOL wrote
- PostgreSQL read model: the accounts and the journal of a closed day are loaded next to the current ones, compared with the closing balance of the batch, and switched in one transaction. A load that is killed or does not match changes nothing for readers

Planned:

- FastAPI service that validates transactions with the COBOL module `VALIDTXN` in the same process, with idempotent requests
- Nightly hand-off to the COBOL batch and back: every transaction is posted or rejected exactly once, also after a crash
- Java rewrite of the interest calculation behind a switch (`cobol`, `shadow`, `java`), proven byte-for-byte equivalent
- Web console, Docker Compose demo and a Helm chart

## Tech stack

Python 3.12, FastAPI, pytest, Hypothesis, GnuCOBOL, Java 21, PostgreSQL, Docker, Kubernetes, Helm.

## Getting started

Prerequisites: Python 3.12+, Git, GnuCOBOL 3.2 (`sudo apt install gnucobol3`), make, Docker.

```bash
git clone --recurse-submodules https://github.com/phuochuyy/cobol-bank-modernization
cd cobol-bank-modernization
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
make          # the COBOL programs of the batch and of this project
```

## Usage

```bash
bankmod copybook show legacy/copybooks/ACCTREC.cpy     # fields with offset, length and type
bankmod convert --copybook legacy/copybooks/ACCTIN.cpy --in legacy/data/accounts.txt --out accounts.jsonl
```

`--encoding ebcdic` reads code page 037, `--format fixed` reads records without line ends.

Run one night of the batch and load it into PostgreSQL:

```bash
docker run -d --name bank-db -p 127.0.0.1:5440:5432 -e POSTGRES_PASSWORD=bank postgres:17-alpine
export DATABASE_URL=postgresql://postgres:bank@127.0.0.1:5440/postgres
export WORK_DIR=$PWD/work

bankmod db init                             # tables and views
legacy/scripts/init-master.sh 20261213      # opening balances
bankmod load 20261213
legacy/scripts/run-eod.sh 20261214          # ends with RC 4: the sample day has rejected transactions
bankmod load 20261214                       # the views current_account and posted_journal
```

## Running tests

Tests that need GnuCOBOL or PostgreSQL are skipped when it is missing. PostgreSQL is a throwaway Docker container, or the
server in `TEST_DATABASE_URL`.

```bash
pytest
ruff check .
helm lint deploy/helm/cobol-bank
```

## Project structure

```
legacy/                    cobol-bank-batch (git submodule)
src/bankmod/               Python package: copybook/, load.py, schema.sql, api/, parallel_run/
cobol/                     COBOL programs used only for modernization
rewrite-java/              Java 21 rewrite of INTCALC
deploy/helm/cobol-bank/    Helm chart
tests/                     pytest tests
```

## Documentation

- [docs/PLAN.md](docs/PLAN.md): goals, target architecture, technology and milestones
