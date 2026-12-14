# rewrite-java/

Java 21 rewrite of the legacy `INTCALC` program (milestone M4): a Maven project using
`BigDecimal` with `RoundingMode.HALF_EVEN`. Its output must match the COBOL program
byte for byte. The parallel-run harness (`src/bankmod/parallel_run/`) proves that.
