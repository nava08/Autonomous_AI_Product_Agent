-- Fictional Collections data for the sandbox (no real customers).
-- created_at is ISO-8601: gateway rows are UTC ('Z'); legacy field-app rows carry '+05:30'.
-- The business day is the IST calendar day (Asia/Kolkata, UTC+05:30).

CREATE TABLE accounts (
    id            INTEGER PRIMARY KEY,
    customer_name TEXT NOT NULL,
    agent_code    TEXT NOT NULL,
    outstanding   INTEGER NOT NULL
);

CREATE TABLE payments (
    id         INTEGER PRIMARY KEY,
    ref        TEXT NOT NULL UNIQUE,
    account_id INTEGER NOT NULL REFERENCES accounts(id),
    amount     INTEGER NOT NULL,              -- rupees
    status     TEXT NOT NULL CHECK (status IN ('SUCCESS', 'REVERSED', 'FAILED')),
    created_at TEXT NOT NULL
);

CREATE TABLE call_logs (
    id           INTEGER PRIMARY KEY,
    account_id   INTEGER NOT NULL REFERENCES accounts(id),
    agent_code   TEXT NOT NULL,
    attempted_at TEXT NOT NULL,               -- IST local time
    outcome      TEXT NOT NULL CHECK (outcome IN ('CONNECTED', 'NO_ANSWER', 'BLOCKED_WINDOW'))
);

INSERT INTO accounts VALUES
 (1001, 'Customer A', 'A3', 42000), (1002, 'Customer B', 'A3', 18000),
 (1003, 'Customer C', 'A7', 65000), (1004, 'Customer D', 'A7', 9000),
 (1005, 'Customer E', 'A9', 27000);

-- S5 timezone rows (see docs/implementation_plan.md "S5 specification").
INSERT INTO payments (ref, account_id, amount, status, created_at) VALUES
 ('P1', 1001, 1000, 'SUCCESS', '2026-12-01T20:00:00Z'),        -- IST 02 Dec 01:30
 ('P2', 1002, 1100, 'SUCCESS', '2026-12-02T03:00:00Z'),        -- IST 02 Dec 08:30
 ('P3', 1003, 1200, 'SUCCESS', '2026-12-02T19:00:00Z'),        -- IST 03 Dec 00:30
 ('P4', 1004, 1300, 'SUCCESS', '2026-12-02T23:45:00+05:30'),   -- IST 02 Dec 23:45
 ('P5', 1005, 1400, 'SUCCESS', '2026-12-02T00:15:00+05:30');   -- IST 02 Dec 00:15

-- S1 day 2026-12-05: all times are IST daytime, so no timezone effect.
-- SUCCESS total = 10200; REVERSED + FAILED add 2700 (buggy dashboard shows 12900).
INSERT INTO payments (ref, account_id, amount, status, created_at) VALUES
 ('P6',  1001, 2500, 'SUCCESS',  '2026-12-05T04:10:00Z'),
 ('P7',  1002, 1500, 'SUCCESS',  '2026-12-05T05:20:00Z'),
 ('P8',  1003, 3000, 'SUCCESS',  '2026-12-05T06:45:00Z'),
 ('P9',  1003, 1800, 'REVERSED', '2026-12-05T07:05:00Z'),
 ('P10', 1004, 2000, 'SUCCESS',  '2026-12-05T08:30:00Z'),
 ('P11', 1005,  900, 'FAILED',   '2026-12-05T09:15:00Z'),
 ('P12', 1005, 1200, 'SUCCESS',  '2026-12-05T11:40:00Z');

-- 2026-12-06: only SUCCESS payments (used by the app's own dashboard test).
INSERT INTO payments (ref, account_id, amount, status, created_at) VALUES
 ('P13', 1001,  700, 'SUCCESS',  '2026-12-06T05:00:00Z'),
 ('P14', 1002,  800, 'SUCCESS',  '2026-12-06T06:00:00Z');

-- Other days.
INSERT INTO payments (ref, account_id, amount, status, created_at) VALUES
 ('P15', 1003, 5000, 'SUCCESS',  '2026-12-04T06:00:00Z'),
 ('P16', 1003, 2200, 'REVERSED', '2026-12-04T07:30:00Z'),
 ('P17', 1004,  600, 'REVERSED', '2026-12-07T05:45:00Z'),
 ('P18', 1001, 3300, 'SUCCESS',  '2026-12-07T08:00:00Z');

INSERT INTO call_logs (account_id, agent_code, attempted_at, outcome) VALUES
 (1001, 'A3', '2026-12-05T10:02:00+05:30', 'CONNECTED'),
 (1002, 'A3', '2026-12-05T18:55:00+05:30', 'NO_ANSWER'),
 (1004, 'A7', '2026-12-05T19:05:00+05:30', 'BLOCKED_WINDOW'),
 (1003, 'A7', '2026-12-05T19:31:00+05:30', 'BLOCKED_WINDOW'),
 (1005, 'A9', '2026-12-06T07:45:00+05:30', 'BLOCKED_WINDOW'),
 (1005, 'A9', '2026-12-06T08:10:00+05:30', 'CONNECTED');
