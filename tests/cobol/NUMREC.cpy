      * One number in every supported format
       01  NUM-REC.
           05  NUM-PACKED-ODD          PIC S9(7)V99 COMP-3.
           05  NUM-PACKED-EVEN         PIC S9(8)V99 COMP-3.
           05  NUM-PACKED-UNSIGNED     PIC 9(7)V99 COMP-3.
           05  NUM-TRAILING            PIC S9(7)V99.
           05  NUM-LEADING             PIC S9(7)V99 SIGN IS LEADING.
           05  NUM-TRAILING-SEP        PIC S9(7)V99
                                       SIGN TRAILING SEPARATE.
           05  NUM-LEADING-SEP         PIC S9(7)V99
                                       SIGN IS LEADING SEPARATE.
           05  NUM-UNSIGNED            PIC 9(7)V99.
           05  NUM-TABLE OCCURS 3 TIMES
                                       PIC S9(7)V99 COMP-3.
