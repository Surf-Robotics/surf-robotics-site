CREATE TABLE desktop_signins (
    id TEXT PRIMARY KEY,
    challenge TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    remember_device INTEGER NOT NULL DEFAULT 0,
    member_id TEXT,
    member_version TEXT,
    approved_at INTEGER,
    consumed_at INTEGER
);
CREATE INDEX desktop_signins_expiry ON desktop_signins(expires_at);
