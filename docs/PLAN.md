# Plan: cobol-bank-modernization

Modernize the COBOL batch system of project 1 (`cobol-bank-batch`) **without getting a single number wrong**.
This is **project 2 of 2** in the portfolio.

## 1. Goals

- Read the legacy data: parse copybooks and decode fixed-width, COMP-3 and EBCDIC records.
- Open the old system up through a REST API, while COBOL stays the system of record.
- Rewrite one module (INTCALC) in Java and **prove** it gives identical results with a parallel run.
- Package and run everything on Kubernetes: locally with k3d, then on OpenShift.
- Estimated time: **6–7 weeks**. M1 can start now (the copybooks are fixed); M4 onwards needs project 1 to finish its M4 (INTCALC).

**One-line summary:** "Modernized a COBOL batch system: a copybook reader, a REST API that wraps the COBOL logic, a Java rewrite of the interest module proven byte-for-byte equivalent on tens of thousands of records, and the batch deployed as a Kubernetes Job with Helm."

## 2. Target architecture

```
                 ┌──────────────── Kubernetes (k3d / OpenShift) ─────────────────┐
                 │                                                               │
 client ──HTTP──►│ API (FastAPI) ──ctypes──► COBOL module VALIDTXN (libcob)      │
                 │     │   ▲                                                     │
                 │     │   └── reads ── Postgres (read model, reloaded nightly)  │
                 │     └── writes new txns ──► pending_txn ──export──► TXNIN     │
                 │                                                               │
                 │ CronJob EODBATCH: COBOL batch (project 1) ── PVC: data/, work/│
                 │     └── after the batch: unload master ─► load Postgres       │
                 │                                                               │
                 │ parallel-run Job: INTCALC (COBOL) ⇄ InterestCalculator (Java) │
                 └───────────────────────────────────────────────────────────────┘
```

Principle: **COBOL stays the source of truth.** Postgres is only a read model. New transactions from the API are queued and fed into the nightly batch, the way real banks replace systems piece by piece with the strangler pattern.

## 3. Technology

| Part | Choice |
|------|--------|
| Copybook parser, API, parallel run | Python 3.12+, FastAPI, pytest, Hypothesis |
| Database | PostgreSQL 17 |
| Module rewrite | Java 21, Maven, JUnit 5, `BigDecimal` with `RoundingMode.HALF_EVEN` |
| Containers | Docker, Docker Compose (local) |
| Deployment | Kubernetes: k3d locally, Helm chart, tested on the OpenShift Developer Sandbox |
| Monitoring | Prometheus, Grafana |
| CI | GitHub Actions |

## 4. Milestones

### M0. Project skeleton (done)
Folder layout, Python package, empty Helm chart, CI.

### M1. Copybook parser (weeks 1–2)
- Parse the project 1 copybooks into a list of fields: name, level, offset, length, type.
- Support `PIC X`, `PIC 9`, `S`, `V`, `COMP-3`, `SIGN LEADING SEPARATE`, `REDEFINES`, `OCCURS`, `FILLER` and level 88.
- Decode records into a `dict` with `Decimal` values, in both ASCII and EBCDIC (code page 037).
- CLI: `bankmod copybook show ACCTREC.cpy`, `bankmod convert --copybook ... --in ... --out x.jsonl`.
- **Done when:** the computed lengths match the copybook comments (ACCTIN 77, ACCTREC 75, TXNREC 53, REJREC 97), and COMP-3 decoding is tested for negative numbers, zero and the maximum value.

### M2. Data migration to Postgres (week 2)
- Add the COBOL program `ACCTUNLD` (in `cobol/`): it reads the indexed master and writes a fixed-length sequential file. This is how it is done on a real mainframe: unload VSAM before moving the data.
- Generate the SQL schema from the copybook, load the data, then **reconcile**: record counts and total balances must match.
- **Done when:** `bankmod migrate` gives the same result when run repeatedly, and the reconciliation command reports a match.

### M3. REST API (week 3)
- `GET /accounts/{id}` and `GET /branches/{code}/accounts`, read from Postgres.
- `POST /transactions`, validated by **the COBOL logic itself**: the `VALIDTXN` subprogram from project 1 (rules R001–R005, also called by TXNVALID) is built as a shared library (`cobc -m`) and called from Python through `ctypes`. Valid transactions go into the `pending_txn` table and are exported to a TXNIN file every night.
- OpenAPI docs and API tests with pytest.
- **Done when:** the same invalid transaction is rejected with the same reason code by the API and by the batch.

### M4. INTCALC rewrite in Java (week 4)
- Maven project in `rewrite-java/`: read the unload file (with its own COMP-3 decoding), compute interest as in section 3.3 of the project 1 PLAN, and write the result in the same format.
- Use `BigDecimal`, never `double`.
- **Done when:** JUnit tests cover rounding at exactly .5, negative balances, zero, and non-savings accounts.

### M5. Parallel run: prove equivalence (weeks 4–5)
- The runner (`src/bankmod/parallel_run/`) generates data, runs the COBOL INTCALC and the Java version on the same input, compares them byte by byte, and reports each difference by field (using the copybook parser).
- Use Hypothesis to generate edge cases. Run at least 50,000 accounts.
- Break it on purpose once (for example, switch to `HALF_UP`) and record that the comparison caught it.
- **Done when:** CI runs the parallel run on every commit with 0 differences.

### M6. Containers (week 5)
- Images for the COBOL batch (libcob runtime only), the API and the Java module. Multi-stage builds, running as a non-root user.
- `docker compose up` starts everything locally.

### M7. Kubernetes with Helm (weeks 5–6)
- A local k3d cluster.
- Helm chart `deploy/helm/cobol-bank/`:
  - CronJob EODBATCH, running `run-eod.sh` from project 1.
  - PersistentVolumeClaim for `data/` and `work/`.
  - API: Deployment, Service, Ingress.
  - Postgres: StatefulSet.
  - Configuration through a ConfigMap, passwords through a Secret.
  - Parallel-run Job.
- A document mapping JCL to Kubernetes: JOB ↔ Job, DD ↔ volumes and env, COND ↔ exit-code handling, scheduler ↔ CronJob.
- Stretch goal: one pod per step with Argo Workflows, with run conditions like `COND`.
- **Done when:** `helm install` on a fresh k3d cluster runs the job and serves the API.

### M8. OpenShift (week 6)
- Deploy the chart to the OpenShift Developer Sandbox. Check its terms of use before starting.
- Handle the differences: containers run with a random UID (SCC), and Routes replace Ingress.
- Write it up in `docs/openshift-notes.md`.

### M9. Monitoring (weeks 6–7)
- The API exposes Prometheus metrics. The batch pushes run time, reject counts and the return code of each step.
- One Grafana dashboard, with a screenshot in the README.

### M10. Final polish (week 7)
- Record the key decisions as ADRs in `docs/adr/`, for example why COBOL stays the system of record, and why a Kubernetes Job rather than serverless for the batch.
- README with a diagram, a 3-command demo and the parallel-run results.
- Write a blog post: "Rewriting COBOL without losing a cent".

## 5. Out of scope

- Automatic translation of all the COBOL to Java with a tool: this project shows *how to verify*, not mass translation.
- Paid cloud providers (AWS, Azure, GCP).

## 6. Link with project 1

- Project 1 is mounted in `legacy/` as a git submodule. Update it with `git submodule update --remote legacy`.
- The copybooks and business rules in `legacy/docs/PLAN.md` are the contract between the two projects. Do not change them here: change them in project 1, then update the submodule.
- `VALIDTXN` lives in project 1 because the batch and the API must share one set of rules. COBOL programs used only for modernization (such as `ACCTUNLD`) live in `cobol/` in this project.
