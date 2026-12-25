# cobol-bank-modernization

Modernizing a COBOL bank batch system without changing a single number.

Status: early stage. The copybook parser (M1) is done; the milestones are in [docs/PLAN.md](docs/PLAN.md).

The legacy system is [cobol-bank-batch](https://github.com/phuochuyy/cobol-bank-batch), an end-of-day bank batch in COBOL, included here as the `legacy/` submodule.

## Features

Done:

- Copybook parser and record codec: offsets and lengths from the COBOL source, `COMP-3`, signs and EBCDIC decoded to exact `Decimal` values. The tests compare it with records that GnuCOBOL wrote

Planned:

- PostgreSQL read model that switches to the next business day in one transaction, while requests are served
- FastAPI service that validates transactions with the COBOL module `VALIDTXN` in the same process, with idempotent requests
- Nightly hand-off to the COBOL batch and back: every transaction is posted or rejected exactly once, also after a crash
- Java rewrite of the interest calculation behind a switch (`cobol`, `shadow`, `java`), proven byte-for-byte equivalent
- Web console, Docker Compose demo and a Helm chart

## Tech stack

Python 3.12, FastAPI, pytest, Hypothesis, GnuCOBOL, Java 21, PostgreSQL, Docker, Kubernetes, Helm.

## Getting started

Prerequisites: Python 3.12+, Git.

```bash
git clone --recurse-submodules https://github.com/phuochuyy/cobol-bank-modernization
cd cobol-bank-modernization
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
```

## Usage

```bash
bankmod copybook show legacy/copybooks/ACCTREC.cpy     # fields with offset, length and type
bankmod convert --copybook legacy/copybooks/ACCTIN.cpy --in legacy/data/accounts.txt --out accounts.jsonl
```

`--encoding ebcdic` reads code page 037, `--format fixed` reads records without line ends.

## Running tests

The codec tests compile a COBOL program and are skipped without GnuCOBOL (`sudo apt install gnucobol3`).

```bash
pytest
ruff check .
helm lint deploy/helm/cobol-bank
```

## Project structure

```
legacy/                    cobol-bank-batch (git submodule)
src/bankmod/               Python package: copybook/, api/, parallel_run/
cobol/                     COBOL programs used only for modernization
rewrite-java/              Java 21 rewrite of INTCALC
deploy/helm/cobol-bank/    Helm chart
tests/                     pytest tests
```

## Documentation

- [docs/PLAN.md](docs/PLAN.md): goals, target architecture, technology and milestones
