# Plan: cobol-bank-modernization

Put an online bank in front of the COBOL batch of project 1 (`cobol-bank-batch`), then replace one of its modules while
it keeps running, **without getting a single number wrong**. This is **project 2 of 2** in the portfolio.

## 1. Goals

- Customers use an API during the day; the COBOL batch still decides every night. Nothing is lost, posted twice or left
  without an answer on the way between the two.
- One module (INTCALC) moves to Java step by step: first in the shadow of the COBOL program, then in its place, with a
  way back.
- It can be seen: a small web console shows a transaction from "pending" to "posted" or "rejected".
- It runs with one command on a laptop, and on Kubernetes.

**One-line summary:** "Put a REST API in front of a nightly COBOL batch with exactly-once hand-off, and replaced its
interest module with Java behind a switch, after a shadow run proved the output identical byte for byte."

### How it differs from project 1

| | Project 1 | Project 2 |
|---|---|---|
| Subject | The batch itself | What is built around a batch that must not change |
| Time | One run per night | Requests all day, and the hand-off to the night |
| Database | Oracle, loaded after the batch and reconciled in SQL | PostgreSQL, serving requests while the next day is loaded |
| Failure | Restart a step, restart from a checkpoint | A request sent twice, a crash between two systems |
| Replacement | SQLPOST runs next to ACCTUPDT, results compared afterwards | Java takes the place of INTCALC inside the job, with a switch and a way back |
| Skills shown | COBOL, JCL, SQL | Python, Java, API design, containers, Kubernetes |

So this project does not repeat the SQL reconciliation, the control totals or a second posting program.

## 2. Target architecture

```
            day                                    night
 browser ─► web console                    ┌─► TXNIN ─► EODBATCH (project 1, unchanged)
              │                            │              │  STEP40: cobol | shadow | java
 client ─► API (FastAPI) ─► pending_txn ───┘              ▼
              │   │              ▲                 journal, rejects, master
              │   │              └── posted / rejected ◄──┤
              │   └─► VALIDTXN (COBOL, in process)        │
              └─ reads ─► snapshot of the accounts ◄──────┘
```

- **COBOL decides.** The API checks a transaction with the COBOL rules and queues it. Only the batch changes a balance.
- **Project 1 is not changed.** Its scripts already take `WORK_DIR`, `DATA_DIR` and `BIN_DIR` from outside; everything
  here plugs in there. What still has to change goes to project 1 first, then the submodule is updated.

## 3. Technology

| Part | Choice |
|------|--------|
| Copybook codec, API, night jobs | Python 3.12+, FastAPI, psycopg, pytest, Hypothesis |
| COBOL in the API | `VALIDTXN` built with `cobc -m`, called through `ctypes` |
| Database | PostgreSQL 17, plain SQL |
| Module rewrite | Java 21, Maven wrapper, JUnit 5, `BigDecimal` |
| Web console | Server-rendered HTML with a little JavaScript, no framework and no build step |
| Run | Docker Compose; then Helm on k3d |
| CI | GitHub Actions; jobs with COBOL run in `debian:trixie` (GnuCOBOL 3.2, as in project 1) |

## 4. Milestones

### M0. Project skeleton (done)
Folder layout, Python package, empty Helm chart, CI.

### M1. Copybook parser (done)
- Parse the project 1 copybooks into a list of fields: name, level, offset, length, type.
- Support `PIC X`, `PIC 9`, `S`, `V`, `COMP-3`, `SIGN LEADING SEPARATE`, `REDEFINES`, `OCCURS`, `FILLER` and level 88.
- Decode records into a `dict` with `Decimal` values, in both ASCII and EBCDIC (code page 037).
- CLI: `bankmod copybook show ACCTREC.cpy`, `bankmod convert --copybook ... --in ... --out x.jsonl`.
- **Done when:** the computed lengths match the copybook comments (ACCTIN 77, ACCTREC 75, TXNREC 53, REJREC 97), and COMP-3 decoding is tested for negative numbers, zero and the maximum value.
- Decided while building it:
  - A clause that is not supported (`COMP`, `SYNC`, `OCCURS DEPENDING ON`, edited pictures) is an error. Skipping it would
    shift every field after it.
  - Decoding is strict: a digit, sign or unused half byte that does not fit the picture is an error with the field name
    and the bytes. `convert --bad-fields null` reports it and goes on, because reject files hold bad amounts on purpose.
  - Numbers are strings in the JSON output: many JSON readers turn numbers into floats.
  - The tests do not trust the codec to check itself: a COBOL program (`tests/cobol/CODECREF.cbl`) writes the numbers in
    every format with GnuCOBOL, and the codec must read them and write the same bytes again.
  - `encode_record` (the way back) is included, because M3 to M5 need to write records.
- **Open, needs the owner:** decode a real EBCDIC file. Copy the VSAM master on IBM Z Xplore to a flat file (IDCAMS
  `REPRO`), download it in **binary**, and compare it with the text unload of the same master. Until then EBCDIC is
  tested only with bytes from the code page table.

### M2. Accounts in PostgreSQL, always readable (done)
- COBOL program `ACCTUNLD` (`cobol/`): reads the indexed master and writes fixed-length ACCTREC records, `COMP-3`
  included. The codec of M1 decodes them. (ACCTDUMP of project 1 writes text and drops `ACCT-LAST-TXN-DATE`.)
- Tables: `snapshot` (business date, state), `account` (one row per account and snapshot), `journal`.
- `bankmod load DATE` builds the new snapshot next to the current one, compares count and total with the closing record
  in DAYCTL, then switches in one transaction. Readers see the old day or the new day, never a mixture.
- **Done when:** a reader that polls during a load never sees a total that is not one of the two closing balances; a
  load that is killed or does not match the closing balance changes nothing for readers; loading twice gives the same
  rows.
- Decided while building it:
  - Readers use two views, `current_account` and `posted_journal`. A view finds the snapshot and its rows in one
    statement; two statements could meet two different days.
  - The journal rows belong to a snapshot too, so accounts and movements switch together. The snapshots of earlier days
    stay as history; loading a day again replaces its snapshot.
  - Only the last day in DAYCTL can be loaded, and only when it is closed: the master has no older state. DAYCTL is read
    again before the switch, to notice a batch that started during the load.
  - The journal has no closing total in DAYCTL. Instead, the last movement of every account must leave the balance that
    the master has. This finds a journal that is cut off or belongs to another run.
  - If a day was never loaded, the next one loads with a warning: its movements are missing in the history. The night
    (M4) must therefore load a day before it opens the next one.
  - No rule of the batch checks `TXN-TIME`, or that the opening date of an account is in the calendar. Such a value is
    loaded as null instead of stopping the load.
  - The kill tests stop the load with a database lock at a known point and send SIGKILL there, so the program needs no
    code for its tests.

### M3. The API by day
- `GET /accounts/{id}`: the booked balance (from the batch), the pending transactions, and the expected balance.
  `GET /accounts/{id}/transactions`, with pages.
- `POST /transactions`: builds a TXNREC record with the codec and calls `VALIDTXN`. R001–R005 come back as an error with
  the COBOL reason code and text; the API has no copy of the rules. A valid one is stored and answered with 202.
- **Sent twice, posted once:** the `Idempotency-Key` header is required. The same key and body give the first answer
  again; the same key with another body is an error.
- **Business date:** the day after the last one in DAYCTL that was closed, not the calendar date.
- **Not enough money** is decided at night (R006), in the order of the batch. The API only warns when the expected
  balance would be negative.
- Transaction ids are `A` + YYMMDD + 5 digits, 12 characters like those of the branch file, which start with `T`.
- API key per client from the environment. No user accounts.
- Known limit to handle: the COBOL runtime is not made for several threads, so calls go through one lock. Measure it.
- **Done when:** for every transaction of the sample day, the API and TXNVALID give the same reason code; 50 parallel
  requests with the same key leave one row; the OpenAPI page documents every error.

### M4. The night: hand-off without loss
This is the heart of the project. The states of a transaction:

```
PENDING ──► EXPORTED ──► POSTED
                    └──► REJECTED (reason code from the batch)
```

- `bankmod night DATE` does the whole night: close the day for new requests (later ones get the next date), export the
  pending transactions and add them to the branch file as `TXNIN`, run EODBATCH, load the snapshot (M2), and give every
  exported transaction its result from the journal or the reject file.
- Every step can be repeated: the export of a day is fixed by its first run, and the results are found by transaction id.
  An exported transaction that is neither in the journal nor in the rejects is an error that stops the night.
- The API stays up during the night: it reads the old snapshot and takes transactions for the next day.
- **Done when:** the night is killed after each step in turn and started again, and always ends with the same tables and
  files as an undisturbed night; requests sent during the night are all posted exactly once, that night or the next.

### M5. INTCALC in Java
- Maven project `rewrite-java/`: reads the ACCTUNLD file (its own `COMP-3` decoding), calculates interest by the rules in
  section 3.3 of the project 1 plan, writes journal records in the JRNREC layout, the new balances and the two control
  totals.
- `BigDecimal` with `HALF_EVEN` on the exact product, one rounding at the end. `double` is not used anywhere.
- **Differential test:** Hypothesis generates accounts, both programs run on them, and the files are compared byte by
  byte; a difference is reported by field with the codec, and Hypothesis shrinks it to the smallest account that shows it.
  50,000 accounts in one file, with many exact halves.
- **Done when:** CI runs it with 0 differences, and a Java version with `HALF_UP` is caught.

### M6. The switch: cobol, shadow, java
- A directory of programs for `BIN_DIR` where `intcalc` is a wrapper. The setting `INTEREST_ENGINE` chooses:
  - `cobol`: the original program.
  - `shadow`: COBOL does the work, Java calculates the same from a copy. A difference is recorded and reported, and never
    changes or stops the night.
  - `java`: Java calculates, and a small COBOL program `ACCTAPPL` writes the new balances to the master, because the
    indexed file belongs to COBOL.
- **RECON of project 1 is the judge:** it reconciles the journal, the control totals and the master without knowing which
  program wrote them.
- A runbook: how many clean shadow nights before the switch, who decides, how to go back.
- **Done when:** ten nights in shadow without a difference; one night with each engine gives the same master, journal and
  report; the switch back works after a night with Java; a wrong Java version is recorded in shadow and stopped by RECON
  in `java`, if RECON can see that error. Record what it cannot see: that is the reason for the shadow nights.

### M7. Web console and demo
- One page per question: an account with its booked and expected balance; a form to send a transaction; the queue with its
  states; the nights with return codes, engine and shadow differences.
- `docker compose up` starts PostgreSQL, the API with the console, and the sample day. Images are multi-stage, run as a
  non-root user, and contain only the COBOL runtime. A button-free demo script plays a day and a night in a minute.
- README: architecture, a short recording of the demo, the result of the shadow nights.
- **Done when:** a visitor with only Docker sees a transaction go from pending to posted by following the README.

### M8. Kubernetes
- Helm chart `deploy/helm/cobol-bank/`: API (Deployment, Service, Ingress), the night (CronJob, never two at a time),
  PostgreSQL (StatefulSet), a volume for the files of the batch, ConfigMap with `INTEREST_ENGINE`, Secret.
- `docs/jcl-to-kubernetes.md`: JOB and Job, DD and volume, COND and exit codes, scheduler and CronJob, restart and
  `backoffLimit`.
- RC 4 is a warning, not a failure: the container must not report it as one.
- **Done when:** CI installs the chart on a new k3d cluster, runs a night, and finds a posted transaction through the API;
  deleting the pod in the middle of the night ends in the same result.

### Optional, after M8
- Metrics for Prometheus and one Grafana dashboard: duration and return code of the nights, queue length, differences.
- OpenShift Developer Sandbox: random user id, Route instead of Ingress. Check its terms of use first.
- A blog post: "Replacing a COBOL module without stopping the bank".

**The project can be shown after M4** (API and hand-off) and is complete after M7. M8 is for jobs that ask for Kubernetes.

## 5. Out of scope

- Translating all the COBOL, or translating it with a tool.
- Real-time posting, transfers between accounts, several currencies: they would change the rules of project 1.
- User accounts, login pages and OAuth. Message brokers such as Kafka: one table is enough for one consumer per night.
- Paid cloud providers.

## 6. Link with project 1

- Project 1 is mounted in `legacy/` as a git submodule, fixed to one commit. Update it on purpose with
  `git submodule update --remote legacy`, and run all tests before committing the new version.
- `legacy/copybooks/` and the rules in section 3 of `legacy/docs/PLAN.md` are the contract. Do not change them here.
- `VALIDTXN` stays in project 1, because the batch and the API must share one set of rules. COBOL programs needed only
  for the modernization (`ACCTUNLD`, `ACCTAPPL`) live in `cobol/` here.

## 7. Risks

| Risk | Checked or planned |
|---|---|
| Calling COBOL from Python | Tried on 26/12/2026: `VALIDTXN` through `ctypes` returns valid, R001 and R003 correctly. Open: threads (M3) |
| Java cannot read the indexed master | COBOL unloads and applies (`ACCTUNLD`, `ACCTAPPL`), Java sees only flat files |
| A runtime error in COBOL ends the whole API process | Records always have the full length; the container restarts the API. Move the call to a worker process if it happens |
| Too much for one person | The order of the milestones: stop after M4 or M7 with something complete |
