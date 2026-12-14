# cobol-bank-modernization

Modernizing a COBOL batch system without changing a single number.

> **Status:** work in progress. Skeleton done; see [docs/PLAN.md](docs/PLAN.md) (in Vietnamese) for milestones.

The legacy system is [cobol-bank-batch](https://github.com/phuochuyy/cobol-bank-batch), an end-of-day bank batch
in COBOL. It is included here as the `legacy/` submodule. This project:

1. **Reads legacy data.** A copybook parser decodes fixed-width, `COMP-3` and EBCDIC records and migrates them to PostgreSQL, with reconciliation.
2. **Opens the system up.** A FastAPI service validates transactions by calling the *same* COBOL validation module through `ctypes`. The COBOL batch remains the system of record.
3. **Rewrites safely.** The interest calculation is rewritten in Java (`BigDecimal`, `HALF_EVEN`). A parallel-run harness proves byte-for-byte equivalence with the COBOL original on generated edge cases.
4. **Runs on Kubernetes.** A Helm chart runs the batch as a CronJob on a persistent volume, plus the API and Postgres. It is tested on k3d and OpenShift.

| Path | Contents |
|------|----------|
| `legacy/` | cobol-bank-batch (git submodule) |
| `src/bankmod/` | Python: `copybook/`, `api/`, `parallel_run/` |
| `cobol/` | COBOL programs used only for modernization (e.g. master unload) |
| `rewrite-java/` | Java 21 rewrite of `INTCALC` |
| `deploy/helm/cobol-bank/` | Helm chart |
| `docs/PLAN.md` | Architecture, stack and milestones |

## Development

```sh
git clone --recurse-submodules https://github.com/phuochuyy/cobol-bank-modernization
python3 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
pytest
```

## License

MIT
