      *================================================================*
      * CODECREF - reference data for the tests of the Python codec
      * Writes numbers in every storage format that the codec supports,
      * so that GnuCOBOL and not the codec decides what the bytes are.
      * Input : NUMIN  one number per line, S9(7)V99 sign leading
      * Output: NUMOUT fixed-length records, copybook NUMREC
      *         ACCTOUT one record of the bank's ACCTREC per number
      *================================================================*
       IDENTIFICATION DIVISION.
       PROGRAM-ID. CODECREF.
       ENVIRONMENT DIVISION.
       INPUT-OUTPUT SECTION.
       FILE-CONTROL.
           SELECT NUMIN-FILE ASSIGN TO "NUMIN"
               ORGANIZATION IS LINE SEQUENTIAL.
           SELECT NUMOUT-FILE ASSIGN TO "NUMOUT"
               ORGANIZATION IS SEQUENTIAL.
           SELECT ACCTOUT-FILE ASSIGN TO "ACCTOUT"
               ORGANIZATION IS SEQUENTIAL.
       DATA DIVISION.
       FILE SECTION.
       FD  NUMIN-FILE.
       01  NUMIN-REC               PIC S9(7)V99
                                   SIGN IS LEADING SEPARATE.
       FD  NUMOUT-FILE.
           COPY NUMREC.
       FD  ACCTOUT-FILE.
           COPY ACCTREC.
       WORKING-STORAGE SECTION.
       01  WS-EOF                  PIC X VALUE "N".
       PROCEDURE DIVISION.
       0000-MAIN.
           OPEN INPUT NUMIN-FILE OUTPUT NUMOUT-FILE ACCTOUT-FILE
           READ NUMIN-FILE AT END MOVE "Y" TO WS-EOF END-READ
           PERFORM UNTIL WS-EOF = "Y"
               MOVE NUMIN-REC TO NUM-PACKED-ODD NUM-PACKED-EVEN
                   NUM-PACKED-UNSIGNED NUM-TRAILING NUM-LEADING
                   NUM-TRAILING-SEP NUM-LEADING-SEP NUM-UNSIGNED
                   NUM-TABLE(1) NUM-TABLE(3)
               MOVE 0 TO NUM-TABLE(2)
               WRITE NUM-REC
               MOVE SPACES TO ACCT-REC
               MOVE "1000000001" TO ACCT-ID
               MOVE "HN01" TO ACCT-BRANCH
               MOVE "NGUYEN VAN AN" TO ACCT-NAME
               MOVE "S" TO ACCT-TYPE
               MOVE "A" TO ACCT-STATUS
               MOVE NUMIN-REC TO ACCT-BALANCE
               MOVE 3.5 TO ACCT-INT-RATE
               MOVE 20200131 TO ACCT-OPEN-DATE
               MOVE 0 TO ACCT-LAST-TXN-DATE
               WRITE ACCT-REC
               READ NUMIN-FILE AT END MOVE "Y" TO WS-EOF END-READ
           END-PERFORM
           CLOSE NUMIN-FILE NUMOUT-FILE ACCTOUT-FILE
           GOBACK.
