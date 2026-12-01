CREATE TABLE IF NOT EXISTS versions (
    target_id TEXT NOT NULL,
    revision TEXT NOT NULL,
    manifest TEXT NOT NULL,
    PRIMARY KEY (target_id, revision)
);
CREATE TABLE IF NOT EXISTS targets (
    target_id TEXT PRIMARY KEY,
    revision TEXT NOT NULL,
    FOREIGN KEY (target_id, revision) REFERENCES versions(target_id, revision)
);
CREATE TABLE IF NOT EXISTS activity (
    id INTEGER PRIMARY KEY,
    target_id TEXT NOT NULL,
    revision TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    title TEXT NOT NULL,
    detail TEXT NOT NULL,
    FOREIGN KEY (target_id, revision) REFERENCES versions(target_id, revision)
);
CREATE TABLE IF NOT EXISTS viewers (
    name TEXT PRIMARY KEY,
    scope TEXT NOT NULL,
    digest TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS memberships (
    name TEXT PRIMARY KEY REFERENCES viewers(name) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK(role IN ('viewer','member','reviewer'))
);
CREATE TABLE IF NOT EXISTS investigations (
    id INTEGER PRIMARY KEY,
    target_id TEXT NOT NULL,
    revision TEXT NOT NULL,
    method TEXT NOT NULL CHECK(method IN ('interview','request','discovery')),
    subject TEXT NOT NULL,
    author TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(target_id,revision) REFERENCES versions(target_id,revision)
);
CREATE TABLE IF NOT EXISTS notes (
    id INTEGER PRIMARY KEY,
    investigation_id INTEGER NOT NULL REFERENCES investigations(id),
    author TEXT NOT NULL,
    kind TEXT NOT NULL,
    body TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS experiments (
    id INTEGER PRIMARY KEY,
    investigation_id INTEGER NOT NULL REFERENCES investigations(id),
    status TEXT NOT NULL,
    plan TEXT NOT NULL,
    result TEXT NOT NULL DEFAULT '{}',
    reviewer TEXT,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS strategies (
    id INTEGER PRIMARY KEY,
    scope TEXT NOT NULL,
    digest TEXT NOT NULL,
    instructions TEXT NOT NULL,
    parent_id INTEGER REFERENCES strategies(id),
    source_note INTEGER REFERENCES notes(id),
    suite_digest TEXT,
    expected_change TEXT,
    counterexample TEXT,
    UNIQUE(scope, id)
);
CREATE TABLE IF NOT EXISTS active_strategies (
    scope TEXT PRIMARY KEY,
    strategy_id INTEGER NOT NULL,
    FOREIGN KEY(scope, strategy_id) REFERENCES strategies(scope, id)
);
CREATE TABLE IF NOT EXISTS investigation_strategies (
    investigation_id INTEGER PRIMARY KEY REFERENCES investigations(id),
    strategy_id INTEGER NOT NULL REFERENCES strategies(id)
);
CREATE TABLE IF NOT EXISTS strategy_evaluations (
    id INTEGER PRIMARY KEY,
    candidate INTEGER NOT NULL REFERENCES strategies(id),
    suite_digest TEXT NOT NULL,
    recommendation TEXT NOT NULL DEFAULT 'interrupted',
    summary TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS strategy_evaluation_cases (
    scope TEXT NOT NULL,
    case_id TEXT NOT NULL,
    candidate INTEGER NOT NULL REFERENCES strategies(id),
    PRIMARY KEY(scope,case_id)
);
CREATE TABLE IF NOT EXISTS strategy_reviews (
    id INTEGER PRIMARY KEY,
    scope TEXT NOT NULL,
    candidate INTEGER NOT NULL REFERENCES strategies(id),
    previous INTEGER NOT NULL REFERENCES strategies(id),
    selected INTEGER NOT NULL REFERENCES strategies(id),
    evaluation INTEGER REFERENCES strategy_evaluations(id),
    reviewer TEXT NOT NULL,
    reason TEXT NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('approve','reject','rollback')),
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS strategy_seals (
    id INTEGER PRIMARY KEY,
    parent INTEGER NOT NULL REFERENCES strategies(id),
    digest TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(parent,digest)
);
CREATE TABLE IF NOT EXISTS strategy_seal_cases (
    seal INTEGER NOT NULL REFERENCES strategy_seals(id),
    case_id TEXT NOT NULL,
    PRIMARY KEY(seal,case_id)
);
CREATE TABLE IF NOT EXISTS strategy_development_runs (
    id INTEGER PRIMARY KEY,
    investigation INTEGER NOT NULL REFERENCES investigations(id),
    strategy INTEGER NOT NULL REFERENCES strategies(id),
    case_id TEXT NOT NULL,
    condition_hash TEXT NOT NULL,
    expected TEXT NOT NULL CHECK(expected IN ('accept','reject')),
    decision TEXT,
    status TEXT NOT NULL DEFAULT 'interrupted',
    note INTEGER UNIQUE REFERENCES notes(id)
);
CREATE TABLE IF NOT EXISTS strategy_case_inputs (
    scope TEXT NOT NULL,
    digest TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('heldout','development')),
    case_id TEXT NOT NULL,
    PRIMARY KEY(scope,digest)
);
CREATE TABLE IF NOT EXISTS strategy_expected_checks (
    strategy INTEGER PRIMARY KEY REFERENCES strategies(id),
    name TEXT NOT NULL
);
-- A reported exposure of held-out answers: the suite hash, a fixed route code and an invited account.
-- No free text is stored, so the answers cannot be copied here.
CREATE TABLE IF NOT EXISTS strategy_contaminations (
    id INTEGER PRIMARY KEY,
    scope TEXT NOT NULL,
    suite_digest TEXT NOT NULL,
    route TEXT NOT NULL CHECK(route IN ('candidate-session','shared-export','access-log','other-confirmed-exposure')),
    reporter TEXT NOT NULL,
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(scope,suite_digest)
);
CREATE TABLE IF NOT EXISTS strategy_reserved_cases (
    scope TEXT NOT NULL,
    case_id TEXT NOT NULL,
    suite_digest TEXT NOT NULL,
    PRIMARY KEY(scope,case_id)
);
