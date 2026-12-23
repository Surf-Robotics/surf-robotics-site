CREATE TABLE livestream_reminders (
    viewer TEXT PRIMARY KEY,
    address BLOB NOT NULL,
    event_key TEXT NOT NULL,
    event_day TEXT NOT NULL,
    offsets TEXT NOT NULL,
    future INTEGER NOT NULL DEFAULT 0,
    language TEXT NOT NULL,
    updated INTEGER NOT NULL
);
CREATE TABLE livestream_deliveries (
    viewer TEXT NOT NULL REFERENCES livestream_reminders(viewer) ON DELETE CASCADE,
    event_key TEXT NOT NULL,
    timing TEXT NOT NULL,
    claimed INTEGER NOT NULL,
    sent INTEGER,
    PRIMARY KEY(viewer, event_key, timing)
);
