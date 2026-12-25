# cobol/

COBOL programs needed only for modernization, built with GnuCOBOL 3.2.
`make` in the root directory builds them into `bin/`.

- `acctunld.cbl`: `ACCTUNLD` unloads the indexed account master to a fixed-length sequential file (milestone M2).

The core batch programs live in the `legacy/` submodule (cobol-bank-batch). Copybooks come from `legacy/copybooks/`.
