CREATE TABLE team_todos (
 id TEXT PRIMARY KEY,
 task TEXT NOT NULL CHECK(length(trim(task)) BETWEEN 1 AND 300),
 created_by TEXT NOT NULL,
 created_at TEXT NOT NULL,
 completed INTEGER NOT NULL DEFAULT 0 CHECK(completed IN (0,1)),
 completed_by TEXT,
 completed_at TEXT
);
CREATE INDEX team_todos_status_date ON team_todos(completed, created_at DESC, id DESC);
