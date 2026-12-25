      *================================================================*
      * ACCTUNLD - utility, not a step of EODBATCH
      * Unload the account master, in key order, to a flat file with
      * the same records: COMP-3 stays COMP-3, no field is left out
      * (ACCTDUMP of project 1 writes text, without the date of the
      * last transaction).
      *
      * Input : ACCTMAST (INDEXED, key ACCT-ID, copybook ACCTREC)
      * Output: ACCTOUT  (SEQUENTIAL, fixed length, copybook ACCTREC)
      * RC    : 0 ok, 12 unexpected FILE STATUS
      *
      * A full disk is RC 12 here: records of fixed length are written
      * at once, not at CLOSE like the text files of the batch.
      *================================================================*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. ACCTUNLD.

       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT ACCTMAST-FILE ASSIGN TO "ACCTMAST"
               ORGANIZATION IS INDEXED
               ACCESS MODE IS SEQUENTIAL
               RECORD KEY IS ACCT-ID
               FILE STATUS IS WS-ACCTMAST-STATUS.
           SELECT ACCTOUT-FILE ASSIGN TO "ACCTOUT"
               ORGANIZATION IS SEQUENTIAL
               FILE STATUS IS WS-ACCTOUT-STATUS.

       DATA DIVISION.
       FILE SECTION.
       FD  ACCTMAST-FILE.
           COPY ACCTREC.
       FD  ACCTOUT-FILE.
       01  ACCTOUT-REC                 PIC X(75).

       WORKING-STORAGE SECTION.
       01  WS-FILE-STATUSES.
           05  WS-ACCTMAST-STATUS      PIC X(2).
               88  ACCTMAST-OK                   VALUE "00".
               88  ACCTMAST-EOF                  VALUE "10".
           05  WS-ACCTOUT-STATUS       PIC X(2).
               88  ACCTOUT-OK                    VALUE "00".

       01  WS-ABORT-INFO.
           05  WS-ABORT-ACTION         PIC X(16).
           05  WS-ABORT-STATUS         PIC X(2).

       01  WS-UNLOADED-COUNT           PIC 9(9)      COMP-3 VALUE 0.
       01  WS-EDIT-COUNT               PIC ZZZ,ZZZ,ZZ9.

       PROCEDURE DIVISION.
       0000-MAIN.
           PERFORM 1000-INIT
           PERFORM 2000-PROCESS UNTIL ACCTMAST-EOF
           PERFORM 9000-TERM
           GOBACK.

       1000-INIT.
           MOVE "OPEN ACCTMAST" TO WS-ABORT-ACTION
           OPEN INPUT ACCTMAST-FILE
           PERFORM 8200-CHECK-ACCTMAST
           MOVE "OPEN ACCTOUT" TO WS-ABORT-ACTION
           OPEN OUTPUT ACCTOUT-FILE
           PERFORM 8100-CHECK-ACCTOUT
           PERFORM 8000-READ-ACCTMAST.

       2000-PROCESS.
           MOVE "WRITE ACCTOUT" TO WS-ABORT-ACTION
           WRITE ACCTOUT-REC FROM ACCT-REC
           PERFORM 8100-CHECK-ACCTOUT
           ADD 1 TO WS-UNLOADED-COUNT
           PERFORM 8000-READ-ACCTMAST.

       8000-READ-ACCTMAST.
           READ ACCTMAST-FILE NEXT RECORD
           IF NOT ACCTMAST-EOF
               MOVE "READ ACCTMAST" TO WS-ABORT-ACTION
               PERFORM 8200-CHECK-ACCTMAST
           END-IF.

       8100-CHECK-ACCTOUT.
           IF NOT ACCTOUT-OK
               MOVE WS-ACCTOUT-STATUS TO WS-ABORT-STATUS
               PERFORM 9900-ABORT
           END-IF.

       8200-CHECK-ACCTMAST.
           IF NOT ACCTMAST-OK
               MOVE WS-ACCTMAST-STATUS TO WS-ABORT-STATUS
               PERFORM 9900-ABORT
           END-IF.

       9000-TERM.
           CLOSE ACCTMAST-FILE
           MOVE "CLOSE ACCTOUT" TO WS-ABORT-ACTION
           CLOSE ACCTOUT-FILE
           PERFORM 8100-CHECK-ACCTOUT
           MOVE WS-UNLOADED-COUNT TO WS-EDIT-COUNT
           DISPLAY "ACCTUNLD: accounts unloaded " WS-EDIT-COUNT
           MOVE 0 TO RETURN-CODE.

       9900-ABORT.
           DISPLAY "ACCTUNLD: " WS-ABORT-ACTION
                   " failed, FILE STATUS " WS-ABORT-STATUS
           MOVE 12 TO RETURN-CODE
           GOBACK.
