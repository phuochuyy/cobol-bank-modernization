-- The read model of the batch (milestone M2). "bankmod db init" runs this file; it can be repeated.
--
-- One snapshot is the state at the close of one business day. It is built next to the current one,
-- and readers see it only when it becomes CURRENT. They use the views below, which find the
-- snapshot and its rows in one statement: two statements could meet two different days.

create table if not exists snapshot (
    snapshot_id     bigint generated always as identity primary key,
    business_date   date          not null,
    state           text          not null check (state in ('LOADING', 'CURRENT', 'HISTORY')),
    closing_count   integer       not null,  -- from DAYCTL, compared with the rows before the switch
    closing_balance numeric(17,2) not null,
    created_at      timestamptz   not null default now()
);
create unique index if not exists snapshot_one_current on snapshot (state) where state = 'CURRENT';
create unique index if not exists snapshot_one_per_day on snapshot (business_date)
    where state <> 'LOADING';

-- ACCTREC. Dates that are zero, or not in the calendar, are null.
create table if not exists account (
    snapshot_id   bigint        not null references snapshot on delete cascade,
    account_id    text          not null,
    branch        text          not null,
    name          text          not null,
    type          text          not null,  -- S savings, C checking
    status        text          not null,  -- A active, F frozen, C closed
    balance       numeric(15,2) not null,
    interest_rate numeric(7,4)  not null,  -- percent per year
    open_date     date,
    last_txn_date date,
    primary key (snapshot_id, account_id)
);

-- JRNREC, the movements of the business day of the snapshot, in the order of the file
create table if not exists journal (
    snapshot_id    bigint        not null references snapshot on delete cascade,
    seq            integer       not null,
    txn_id         text          not null,  -- INTEREST for type I
    account_id     text          not null,
    branch         text          not null,
    type           text          not null,  -- D deposit, W withdrawal, F fee, I interest
    amount         numeric(13,2) not null,  -- always positive
    balance_before numeric(15,2) not null,
    balance_after  numeric(15,2) not null,
    txn_time       time,                    -- null when it is not a time: no rule checks it
    primary key (snapshot_id, seq)
);

create or replace view current_account as
    select s.business_date, s.closing_count, s.closing_balance,
           a.account_id, a.branch, a.name, a.type, a.status, a.balance, a.interest_rate,
           a.open_date, a.last_txn_date
      from snapshot s join account a using (snapshot_id)
     where s.state = 'CURRENT';

create or replace view posted_journal as
    select s.business_date, j.seq, j.txn_id, j.account_id, j.branch, j.type, j.amount,
           j.balance_before, j.balance_after, j.txn_time
      from snapshot s join journal j using (snapshot_id)
     where s.state <> 'LOADING';
