-- Application database schema (app.db) — v2 after the architecture review.
-- 16 tables + 1 full-text index. Tables are created in dependency order and
-- "IF NOT EXISTS" makes the file safe to re-run.
-- Safety rules that must ALWAYS hold are enforced here with CHECKs and triggers,
-- so no bug in Python code can break them.

-- 1. Users and settings -------------------------------------------------------
-- Only HUMANS are users. The AI agent is deliberately NOT a row here, so it can
-- never appear in approvals.decided_by (see section 7).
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

-- 2. Cases (one row per reported problem = the workflow state) ----------------
-- Status may only be changed by app/workflow.py:transition().
CREATE TABLE IF NOT EXISTS cases (
    id           INTEGER PRIMARY KEY,
    requester_id INTEGER NOT NULL REFERENCES users(id),
    title        TEXT NOT NULL,
    status       TEXT NOT NULL DEFAULT 'gathering' CHECK (status IN (
                     'gathering', 'investigating', 'defining_requirements', 'awaiting_approval',
                     'in_delivery', 'awaiting_validation', 'escalated', 'closed')),
    category     TEXT CHECK (category IN ('bug', 'feature', 'enhancement', 'config', 'duplicate')),
    confidence   REAL,
    duplicate_of INTEGER REFERENCES cases(id),
    -- Agent processing state, so user input is never lost when the LLM is unavailable:
    -- pending = a message awaits the agent; running = a turn is in progress; failed = last turn failed (retry allowed)
    agent_status TEXT NOT NULL DEFAULT 'idle' CHECK (agent_status IN ('idle', 'pending', 'running', 'failed')),
    agent_error  TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 3. Knowledge base: docs, rules, past cases, case index, lessons + FTS -------
CREATE TABLE IF NOT EXISTS knowledge_docs (
    id            INTEGER PRIMARY KEY,
    doc_type      TEXT NOT NULL CHECK (doc_type IN (
                      'doc', 'business_rule', 'resolved_case', 'prd', 'case', 'lesson')),
    title         TEXT NOT NULL,
    body          TEXT NOT NULL,
    case_id       INTEGER REFERENCES cases(id),   -- for 'case' and 'lesson' docs
    created_by    TEXT,                           -- 'system', 'agent' or 'user:<id>'
    valid_from    TEXT,
    superseded_by INTEGER REFERENCES knowledge_docs(id),
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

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

-- 4. Conversation and memory --------------------------------------------------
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

-- 5. Agent execution trace (also the evidence store) --------------------------
-- One row per LLM call or tool call, written automatically by the executor.
-- Evidence = rows with is_evidence = 1 and ok = 1. Decisions cite these ids.
-- Separate from audit_log: this records HOW the agent worked.
CREATE TABLE IF NOT EXISTS agent_steps (
    id             INTEGER PRIMARY KEY,
    case_id        INTEGER NOT NULL REFERENCES cases(id),
    turn_id        TEXT NOT NULL,                          -- groups the steps of one run_turn()
    step_no        INTEGER NOT NULL,
    kind           TEXT NOT NULL CHECK (kind IN ('llm', 'tool')),
    tool_name      TEXT,
    reason         TEXT,                                   -- agent's one-line "why"
    args_json      TEXT,                                   -- sanitized, size-bounded
    result_json    TEXT,                                   -- sanitized, size-bounded structured result
    result_excerpt TEXT,                                   -- short human-readable summary
    is_evidence    INTEGER NOT NULL DEFAULT 0 CHECK (is_evidence IN (0, 1)),
    ok             INTEGER NOT NULL DEFAULT 1 CHECK (ok IN (0, 1)),
    error          TEXT,
    provider       TEXT,
    model          TEXT,
    input_tokens   INTEGER,
    output_tokens  INTEGER,
    cost_usd       REAL,
    latency_ms     INTEGER,
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (kind = 'llm' OR tool_name IS NOT NULL),
    CHECK (is_evidence = 0 OR kind = 'tool')
);

CREATE TRIGGER IF NOT EXISTS steps_no_update BEFORE UPDATE ON agent_steps BEGIN
    SELECT RAISE(ABORT, 'agent_steps is append-only');
END;
CREATE TRIGGER IF NOT EXISTS steps_no_delete BEFORE DELETE ON agent_steps BEGIN
    SELECT RAISE(ABORT, 'agent_steps is append-only');
END;

-- Classification history (never updated). evidence_refs = JSON list of agent_steps.id,
-- validated in app/trace.py:validate_evidence_refs() before insert.
CREATE TABLE IF NOT EXISTS classifications (
    id            INTEGER PRIMARY KEY,
    case_id       INTEGER NOT NULL REFERENCES cases(id),
    category      TEXT NOT NULL CHECK (category IN ('bug', 'feature', 'enhancement', 'config', 'duplicate')),
    rationale     TEXT NOT NULL,
    confidence    REAL NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    evidence_refs TEXT NOT NULL DEFAULT '[]',
    -- 'proposed' = waiting for PM approval (e.g. bug -> intended behaviour); the accepted one stays in force
    status        TEXT NOT NULL DEFAULT 'accepted' CHECK (status IN ('accepted', 'proposed', 'rejected')),
    created_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 6. Fix attempts (each passing attempt can carry one PR) ---------------------
CREATE TABLE IF NOT EXISTS fix_attempts (
    id             INTEGER PRIMARY KEY,
    case_id        INTEGER NOT NULL REFERENCES cases(id),
    attempt_no     INTEGER NOT NULL,
    hypothesis     TEXT NOT NULL CHECK (length(trim(hypothesis)) > 0),  -- root-cause hypothesis
    evidence_refs  TEXT NOT NULL,                                       -- JSON list of agent_steps.id
    confidence     REAL,                                                -- recorded for evaluation only
    edits_json     TEXT NOT NULL,                                       -- [{path, old_text, new_text}]
    branch         TEXT NOT NULL,
    status         TEXT NOT NULL DEFAULT 'in_progress'
                       CHECK (status IN ('in_progress', 'passed', 'failed', 'error')),
    failure_stage  TEXT CHECK (failure_stage IN ('branch', 'edit', 'test', 'commit', 'rollback', 'record', 'interrupted')),
    rolled_back    INTEGER NOT NULL DEFAULT 0 CHECK (rolled_back IN (0, 1)),
    test_output    TEXT,
    diff_text      TEXT,
    pr_status      TEXT NOT NULL DEFAULT 'none' CHECK (pr_status IN ('none', 'open', 'merged', 'rejected')),
    pr_summary     TEXT,
    reviewed_by    INTEGER REFERENCES users(id),
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at     TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (case_id, attempt_no),
    -- Rule 1: only a PASSED attempt can ever have a PR.
    CHECK (pr_status = 'none' OR status = 'passed')
);

-- Rule 2: once an attempt is finished, its outcome can never be changed
-- (a failed attempt cannot later be "upgraded" to passed).
CREATE TRIGGER IF NOT EXISTS fix_status_final BEFORE UPDATE OF status ON fix_attempts
WHEN OLD.status IN ('passed', 'failed', 'error') AND NEW.status != OLD.status BEGIN
    SELECT RAISE(ABORT, 'fix attempt outcome is final');
END;

-- 7. PRDs and requirement items -----------------------------------------------
-- prds.sections_json is the live content; prd_versions are read-only snapshots.
CREATE TABLE IF NOT EXISTS prds (
    id              INTEGER PRIMARY KEY,
    case_id         INTEGER NOT NULL UNIQUE REFERENCES cases(id),
    status          TEXT NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'in_review', 'approved')),
    sections_json   TEXT NOT NULL DEFAULT '{}',
    current_version INTEGER NOT NULL DEFAULT 0,
    approved_version INTEGER,                -- the exact version a PM approved; any later version needs a new approval
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS prd_versions (
    id             INTEGER PRIMARY KEY,
    prd_id         INTEGER NOT NULL REFERENCES prds(id),
    version        INTEGER NOT NULL,
    content_md     TEXT NOT NULL,
    change_summary TEXT NOT NULL,
    created_by     TEXT NOT NULL,                            -- 'agent' or 'user:<id>'
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (prd_id, version)
);

CREATE TRIGGER IF NOT EXISTS prd_versions_no_update BEFORE UPDATE ON prd_versions BEGIN
    SELECT RAISE(ABORT, 'prd_versions are read-only snapshots');
END;

-- A conflict is a 'conflicted' item that points at the item it contradicts.
-- item_key (R1, R2...) names the logical requirement; edits keep the key and add a new row,
-- so the full history of every requirement is preserved.
CREATE TABLE IF NOT EXISTS requirement_items (
    id               INTEGER PRIMARY KEY,
    prd_id           INTEGER NOT NULL REFERENCES prds(id),
    item_key         TEXT NOT NULL,
    text             TEXT NOT NULL,
    priority         TEXT NOT NULL DEFAULT 'should' CHECK (priority IN ('must', 'should', 'could')),
    rationale        TEXT,                    -- why the stakeholder wants it (kept for conflicts)
    status           TEXT NOT NULL DEFAULT 'proposed'
                         CHECK (status IN ('proposed', 'agreed', 'conflicted', 'superseded', 'rejected')),
    conflicts_with_id INTEGER REFERENCES requirement_items(id),
    source_user_id   INTEGER REFERENCES users(id),
    agreed_by        INTEGER REFERENCES users(id),
    created_at       TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at       TEXT NOT NULL DEFAULT (datetime('now')),
    CHECK (status != 'conflicted' OR conflicts_with_id IS NOT NULL),
    CHECK (status != 'agreed' OR agreed_by IS NOT NULL)
);

-- An agreed requirement's text can never be silently overwritten (S4).
-- At most one ACTIVE row per requirement key (history rows are superseded/rejected/conflicted).
CREATE UNIQUE INDEX IF NOT EXISTS one_active_requirement ON requirement_items(prd_id, item_key)
    WHERE status IN ('proposed', 'agreed');

CREATE TRIGGER IF NOT EXISTS agreed_item_locked BEFORE UPDATE OF text ON requirement_items
WHEN OLD.status = 'agreed' BEGIN
    SELECT RAISE(ABORT, 'agreed requirement text is locked; raise a conflict instead');
END;

-- 8. Tickets (simulated Jira) -------------------------------------------------
CREATE TABLE IF NOT EXISTS tickets (
    id            INTEGER PRIMARY KEY,
    case_id       INTEGER NOT NULL REFERENCES cases(id),
    title         TEXT NOT NULL,
    description   TEXT NOT NULL,
    assignee_id   INTEGER REFERENCES users(id),
    status        TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'in_progress', 'blocked', 'done', 'reopened')),
    blocked_by_id INTEGER REFERENCES tickets(id),
    requirement_refs    TEXT,                -- JSON list of requirement keys (R1...)
    acceptance_criteria TEXT,                -- JSON list of acceptance-criterion ids (AC1...)
    prd_version   INTEGER,                   -- the approved PRD version the ticket implements
    created_by    TEXT,                      -- 'agent' or 'user:<id>'
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 9. Human-in-the-loop approvals and notifications ----------------------------
-- decided_by references users (humans only), so the agent can never approve.
CREATE TABLE IF NOT EXISTS approvals (
    id            INTEGER PRIMARY KEY,
    case_id       INTEGER NOT NULL REFERENCES cases(id),
    approval_type TEXT NOT NULL CHECK (approval_type IN ('prd', 'pr', 'reclassification', 'conflict')),
    target_id     INTEGER,               -- prds.id / fix_attempts.id / classifications.id / requirement_items.id
    target_version INTEGER,              -- for PRD approvals: the exact PRD version being approved
    approver_role TEXT NOT NULL CHECK (approver_role IN ('pm', 'engineer', 'admin')),
    -- superseded = the PRD changed after this approval was requested; it can no longer be decided
    status        TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'superseded')),
    decided_by    INTEGER REFERENCES users(id),
    comment       TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    decided_at    TEXT,
    CHECK (status IN ('pending', 'superseded') OR decided_by IS NOT NULL)
);

-- Rule 3: a PR approval can only exist for a PASSED attempt with an OPEN PR on the same case.
CREATE TRIGGER IF NOT EXISTS pr_approval_requires_passed_attempt BEFORE INSERT ON approvals
WHEN NEW.approval_type = 'pr' AND NOT EXISTS (
    SELECT 1 FROM fix_attempts
    WHERE id = NEW.target_id AND case_id = NEW.case_id AND status = 'passed' AND pr_status = 'open')
BEGIN
    SELECT RAISE(ABORT, 'PR approval requires a passed fix attempt with an open PR');
END;

CREATE TABLE IF NOT EXISTS notifications (
    id         INTEGER PRIMARY KEY,
    case_id    INTEGER REFERENCES cases(id),
    to_user_id INTEGER NOT NULL REFERENCES users(id),
    body       TEXT NOT NULL,
    is_read    INTEGER NOT NULL DEFAULT 0 CHECK (is_read IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 10. Audit log: business events by people and the workflow (append-only) -----
CREATE TABLE IF NOT EXISTS audit_log (
    id           INTEGER PRIMARY KEY,
    case_id      INTEGER REFERENCES cases(id),
    actor        TEXT NOT NULL,                              -- 'agent', 'system' or 'user:<id>'
    action       TEXT NOT NULL,
    details_json TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TRIGGER IF NOT EXISTS audit_no_update BEFORE UPDATE ON audit_log BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;
CREATE TRIGGER IF NOT EXISTS audit_no_delete BEFORE DELETE ON audit_log BEGIN
    SELECT RAISE(ABORT, 'audit_log is append-only');
END;

-- Indexes for the most common lookups ("everything for case X").
CREATE INDEX IF NOT EXISTS idx_messages_case ON messages(case_id);
CREATE INDEX IF NOT EXISTS idx_steps_case    ON agent_steps(case_id);
CREATE INDEX IF NOT EXISTS idx_audit_case    ON audit_log(case_id);
CREATE INDEX IF NOT EXISTS idx_cases_req     ON cases(requester_id);
