CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE users (
 id TEXT PRIMARY KEY, email TEXT NOT NULL, email_hash TEXT NOT NULL UNIQUE,
 password_hash TEXT, session_version TEXT NOT NULL DEFAULT '0'
);
CREATE TABLE administrators (id INTEGER PRIMARY KEY CHECK (id=1), password_hash TEXT NOT NULL, session_version INTEGER NOT NULL DEFAULT 0);
CREATE TABLE pages (slug TEXT PRIMARY KEY, payload TEXT NOT NULL, draft TEXT, version INTEGER NOT NULL DEFAULT 1);
CREATE TABLE posts (id TEXT PRIMARY KEY, title TEXT NOT NULL, date TEXT NOT NULL, category TEXT NOT NULL, status TEXT NOT NULL CHECK(status IN ('draft','published')), position INTEGER NOT NULL, payload TEXT NOT NULL);
CREATE INDEX posts_public_date ON posts(status, date DESC);
CREATE TABLE robots (id TEXT PRIMARY KEY, position INTEGER NOT NULL, payload TEXT NOT NULL);
CREATE TABLE seasons (id TEXT PRIMARY KEY, label TEXT NOT NULL, payload TEXT NOT NULL, draft TEXT);
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE materials (id TEXT PRIMARY KEY, status TEXT NOT NULL CHECK(status IN ('Yes','No','Out of stock','Declined')), position INTEGER NOT NULL, payload TEXT NOT NULL);
CREATE TABLE outreach_responses (id TEXT PRIMARY KEY, kind TEXT NOT NULL, submitted_at TEXT NOT NULL, payload TEXT NOT NULL);
CREATE INDEX outreach_kind_date ON outreach_responses(kind, submitted_at DESC);
CREATE TABLE assets (id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, name TEXT NOT NULL, mime TEXT NOT NULL, size INTEGER NOT NULL, checksum TEXT NOT NULL, legacy_public INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE asset_aliases (url TEXT PRIMARY KEY, asset_id TEXT NOT NULL REFERENCES assets(id) ON DELETE CASCADE);
CREATE TABLE asset_links (owner_kind TEXT NOT NULL, owner_id TEXT NOT NULL, asset_id TEXT NOT NULL REFERENCES assets(id), public INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(owner_kind, owner_id, asset_id));
CREATE TABLE whiteboards (user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE, objects TEXT NOT NULL DEFAULT '[]', version INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE import_runs (source TEXT PRIMARY KEY, report TEXT NOT NULL, imported_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE login_attempts (key TEXT PRIMARY KEY, attempts INTEGER NOT NULL, started_at INTEGER NOT NULL);
