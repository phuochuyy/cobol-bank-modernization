# cobol-bank-modernization

Modernizing a COBOL bank batch system without changing a single number.

Status: early stage. The project skeleton is in place; the milestones are in [docs/PLAN.md](docs/PLAN.md).

The legacy system is [cobol-bank-batch](https://github.com/phuochuyy/cobol-bank-batch), an end-of-day bank batch in COBOL, included here as the `legacy/` submodule.

## Features

Planned:

- Copybook parser that decodes fixed-width, `COMP-3` and EBCDIC records and migrates them to PostgreSQL, with reconciliation
- FastAPI service that validates transactions by calling the same COBOL validation module through `ctypes`, while the COBOL batch stays the system of record
- Java rewrite of the interest calculation (`BigDecimal`, `HALF_EVEN`), with a parallel-run harness that proves byte-for-byte equivalence with the COBOL original
- Helm chart that runs the batch as a Kubernetes CronJob, plus the API and Postgres, on k3d and OpenShift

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

## Running tests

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
