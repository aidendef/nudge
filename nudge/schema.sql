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
