-- Application database schema (app.db).
-- Tables are created in dependency order: a table is created only after
-- every table it references. "IF NOT EXISTS" makes this file safe to re-run.

-- 1. Users and settings -------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    id         INTEGER PRIMARY KEY,
    username   TEXT NOT NULL UNIQUE,
    name       TEXT NOT NULL,
    role       TEXT NOT NULL CHECK (role IN ('requester', 'pm', 'engineer', 'admin')),
    api_token  TEXT NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

-- 2. Knowledge base + full-text search index ----------------------------------
CREATE TABLE IF NOT EXISTS knowledge_docs (
    id            INTEGER PRIMARY KEY,
    doc_type      TEXT NOT NULL CHECK (doc_type IN ('doc', 'business_rule', 'resolved_case', 'prd')),
    title         TEXT NOT NULL,
    body          TEXT NOT NULL,
    valid_from    TEXT,
    superseded_by INTEGER REFERENCES knowledge_docs(id),   -- set when a newer doc replaces this one
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- FTS5 keeps a keyword index of title + body. The triggers keep it in sync.
CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts
    USING fts5(title, body, content='knowledge_docs', content_rowid='id');

CREATE TRIGGER IF NOT EXISTS knowledge_ai AFTER INSERT ON knowledge_docs BEGIN
    INSERT INTO knowledge_fts(rowid, title, body) VALUES (new.id, new.title, new.body);
END;
CREATE TRIGGER IF NOT EXISTS knowledge_ad AFTER DELETE ON knowledge_docs BEGIN
    INSERT INTO knowledge_fts(knowledge_fts, rowid, title, body) VALUES ('delete', old.id, old.title, old.body);
END;
CREATE TRIGGER IF NOT EXISTS knowledge_au AFTER UPDATE ON knowledge_docs BEGIN
    INSERT INTO knowledge_fts(knowledge_fts, rowid, title, body) VALUES ('delete', old.id, old.title, old.body);
    INSERT INTO knowledge_fts(rowid, title, body) VALUES (new.id, new.title, new.body);
END;

-- 3. Cases (one row per reported problem = the workflow state) ----------------
CREATE TABLE IF NOT EXISTS cases (
    id           INTEGER PRIMARY KEY,
    requester_id INTEGER NOT NULL REFERENCES users(id),
    title        TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'gathering' CHECK (status IN (
                     'gathering', 'classified', 'investigating', 'defining_requirements',
                     'awaiting_approval', 'in_delivery', 'awaiting_validation',
                     'closed', 'escalated', 'reopened', 'duplicate')),
    category     TEXT CHECK (category IN ('bug', 'feature', 'enhancement', 'config', 'duplicate')),
    confidence   REAL,
    duplicate_of INTEGER REFERENCES cases(id),
    steps_used   INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 4. Conversation, memory and investigation -----------------------------------
CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY,
    case_id     INTEGER NOT NULL REFERENCES cases(id),
    author_type TEXT NOT NULL CHECK (author_type IN ('user', 'agent', 'system')),
    author_id   INTEGER REFERENCES users(id),               -- NULL for agent/system
    content     TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS case_facts (                     -- structured "what we already know"
    id         INTEGER PRIMARY KEY,
    case_id    INTEGER NOT NULL REFERENCES cases(id),
    key        TEXT NOT NULL,
    value      TEXT NOT NULL,
    source     TEXT NOT NULL CHECK (source IN ('user', 'tool', 'doc')),
    message_id INTEGER REFERENCES messages(id),
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (case_id, key)
);

CREATE TABLE IF NOT EXISTS classifications (                -- full history, never updated
    id           INTEGER PRIMARY KEY,
    case_id      INTEGER NOT NULL REFERENCES cases(id),
    category     TEXT NOT NULL CHECK (category IN ('bug', 'feature', 'enhancement', 'config', 'duplicate')),
    rationale    TEXT NOT NULL,
    confidence   REAL NOT NULL,
    evidence_ids TEXT,                                       -- JSON list of evidence.id
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS evidence (
    id             INTEGER PRIMARY KEY,
    case_id        INTEGER NOT NULL REFERENCES cases(id),
    tool           TEXT NOT NULL,
    query          TEXT,
    result_summary TEXT NOT NULL,
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS feedback (                       -- human corrections of AI decisions
    id         INTEGER PRIMARY KEY,
    case_id    INTEGER NOT NULL REFERENCES cases(id),
    user_id    INTEGER NOT NULL REFERENCES users(id),
    target     TEXT NOT NULL CHECK (target IN ('classification', 'prd', 'fix', 'other')),
    verdict    TEXT NOT NULL CHECK (verdict IN ('correct', 'incorrect')),
    comment    TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 5. Fix attempts and pull requests (sandbox only) ----------------------------
CREATE TABLE IF NOT EXISTS fix_attempts (
    id          INTEGER PRIMARY KEY,
    case_id     INTEGER NOT NULL REFERENCES cases(id),
    attempt_no  INTEGER NOT NULL,
    hypothesis  TEXT NOT NULL,
    file_path   TEXT NOT NULL,
    old_text    TEXT NOT NULL,
    new_text    TEXT NOT NULL,
    branch      TEXT NOT NULL,
    test_output TEXT,
    passed      INTEGER CHECK (passed IN (0, 1)),            -- NULL until tests have run
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (case_id, attempt_no)
);

CREATE TABLE IF NOT EXISTS pull_requests (
    id             INTEGER PRIMARY KEY,
    case_id        INTEGER NOT NULL REFERENCES cases(id),
    fix_attempt_id INTEGER NOT NULL REFERENCES fix_attempts(id),
    branch         TEXT NOT NULL,
    summary        TEXT NOT NULL,
    diff_text      TEXT NOT NULL,
    test_output    TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'approved', 'merged', 'rejected')),
    reviewed_by    INTEGER REFERENCES users(id),
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 6. PRDs, requirement items and conflicts ------------------------------------
CREATE TABLE IF NOT EXISTS prds (
    id              INTEGER PRIMARY KEY,
    case_id         INTEGER NOT NULL UNIQUE REFERENCES cases(id),
    status          TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'in_review', 'approved')),
    current_version INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS prd_versions (                   -- never updated in place
    id             INTEGER PRIMARY KEY,
    prd_id         INTEGER NOT NULL REFERENCES prds(id),
    version        INTEGER NOT NULL,
    content_md     TEXT NOT NULL,
    change_summary TEXT NOT NULL,
    created_by     TEXT NOT NULL,                            -- 'agent' or 'user:<id>'
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (prd_id, version)
);

CREATE TABLE IF NOT EXISTS requirement_items (
    id             INTEGER PRIMARY KEY,
    prd_id         INTEGER NOT NULL REFERENCES prds(id),
    text           TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'proposed' CHECK (status IN ('proposed', 'agreed', 'superseded', 'conflicted')),
    source_user_id INTEGER REFERENCES users(id),
    agreed_by      INTEGER REFERENCES users(id),
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS conflicts (
    id                 INTEGER PRIMARY KEY,
    item_id            INTEGER NOT NULL REFERENCES requirement_items(id),
    new_text           TEXT NOT NULL,
    new_source_user_id INTEGER REFERENCES users(id),
    status             TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'resolved')),
    resolution         TEXT CHECK (resolution IN ('keep_existing', 'accept_new', 'merged')),
    resolution_text    TEXT,
    resolved_by        INTEGER REFERENCES users(id),
    created_at         TEXT NOT NULL DEFAULT (datetime('now')),
    resolved_at        TEXT
);

-- 7. Tickets (simulated Jira) -------------------------------------------------
CREATE TABLE IF NOT EXISTS tickets (
    id          INTEGER PRIMARY KEY,
    case_id     INTEGER NOT NULL REFERENCES cases(id),
    title       TEXT NOT NULL,
    description TEXT NOT NULL,
    assignee_id INTEGER REFERENCES users(id),
    status      TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_progress', 'blocked', 'done', 'reopened')),
    created_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS ticket_deps (
    ticket_id     INTEGER NOT NULL REFERENCES tickets(id),
    depends_on_id INTEGER NOT NULL REFERENCES tickets(id),
    PRIMARY KEY (ticket_id, depends_on_id)
);

-- 8. Human-in-the-loop approvals and notifications (simulated messaging) ------
CREATE TABLE IF NOT EXISTS approvals (
    id            INTEGER PRIMARY KEY,
    case_id       INTEGER NOT NULL REFERENCES cases(id),
    approval_type TEXT NOT NULL CHECK (approval_type IN ('prd', 'pr', 'reclassification', 'conflict')),
    target_id     INTEGER,                                   -- id in prds / pull_requests / conflicts
    approver_role TEXT NOT NULL CHECK (approver_role IN ('pm', 'engineer', 'admin')),
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    decided_by    INTEGER REFERENCES users(id),
    comment       TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    decided_at    TEXT
);

CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY,
    case_id    INTEGER REFERENCES cases(id),
    to_user_id INTEGER NOT NULL REFERENCES users(id),
    body       TEXT NOT NULL,
    is_read    INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 9. Observability ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_log (
    id           INTEGER PRIMARY KEY,
    case_id      INTEGER REFERENCES cases(id),
    actor        TEXT NOT NULL,                              -- 'agent', 'system' or 'user:<id>'
    action       TEXT NOT NULL,
    details_json TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- The audit log is append-only: the database itself rejects edits and deletes.
CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;

CREATE TABLE IF NOT EXISTS llm_calls (
    id            INTEGER PRIMARY KEY,
    case_id       INTEGER REFERENCES cases(id),
    provider      TEXT NOT NULL,
    model         TEXT NOT NULL,
    input_tokens  INTEGER,
    output_tokens INTEGER,
    cost_usd      REAL,
    latency_ms    INTEGER,
    error         TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Indexes for the most common lookups ("everything for case X").
CREATE INDEX IF NOT EXISTS idx_messages_case ON messages(case_id);
CREATE INDEX IF NOT EXISTS idx_audit_case    ON audit_log(case_id);
CREATE INDEX IF NOT EXISTS idx_cases_req     ON cases(requester_id);
