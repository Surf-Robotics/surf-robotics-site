CREATE TABLE workshop_events (
 id TEXT PRIMARY KEY, title TEXT NOT NULL, category TEXT NOT NULL, event_date TEXT NOT NULL,
 event_time TEXT NOT NULL DEFAULT '', location TEXT NOT NULL DEFAULT '', level TEXT NOT NULL DEFAULT '',
 description TEXT NOT NULL DEFAULT '', update_note TEXT NOT NULL DEFAULT '',
 status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','cancelled')),
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE INDEX workshop_events_date ON workshop_events(status,event_date);
INSERT INTO workshop_events(id,title,category,event_date,event_time,location,level,description) VALUES
 ('workshop-cad','Free Community Robotics Workshop: CAD','CAD & 3D Design','2027-01-24','Pending confirmation','Pending confirmation','Beginner; age range to be confirmed','Join our student team to explore how a robot part goes from a sketch to a 3D CAD model.'),
 ('workshop-print','Free Community Robotics Workshop: 3D Printing','3D Printing','2027-02-14','Pending confirmation','Pending confirmation','Beginner; age range to be confirmed','See how a 3D printer builds a robot part one layer at a time and learn how to inspect layers in a slicer.'),
 ('workshop-robotics','Free Community Robotics Workshop: Robotics','Motors & Mechanisms','2027-03-06','Pending confirmation','Pending confirmation','Beginner; age range to be confirmed','Explore how motors, gears, and mechanisms work together to move a competition robot.');
CREATE TABLE workshop_accounts (
 id TEXT PRIMARY KEY, email TEXT NOT NULL, email_hash TEXT NOT NULL UNIQUE,
 password_hash TEXT NOT NULL, session_version INTEGER NOT NULL DEFAULT 0,
 created_at INTEGER NOT NULL
);
CREATE TABLE workshop_pending (
 id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES workshop_events(id),
 email TEXT NOT NULL, parent_name TEXT NOT NULL, children_names TEXT NOT NULL,
 password_hash TEXT, token_hash TEXT, expires_at INTEGER NOT NULL
);
CREATE INDEX workshop_pending_expiry ON workshop_pending(expires_at);
CREATE TABLE workshop_registrations (
 id TEXT PRIMARY KEY, event_id TEXT NOT NULL REFERENCES workshop_events(id),
 owner_type TEXT NOT NULL CHECK(owner_type IN ('team','workshop')), owner_id TEXT NOT NULL,
 parent_name TEXT NOT NULL, children_names TEXT NOT NULL, created_at INTEGER NOT NULL,
 UNIQUE(event_id,owner_type,owner_id)
);
CREATE INDEX workshop_registrations_owner ON workshop_registrations(owner_type,owner_id);
CREATE TABLE workshop_mail (
 id TEXT PRIMARY KEY, recipient TEXT NOT NULL, subject TEXT NOT NULL, body BLOB NOT NULL, event_id TEXT,
 created_at INTEGER NOT NULL, claimed_at INTEGER, sent_at INTEGER, expires_at INTEGER, attempts INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX workshop_mail_pending ON workshop_mail(sent_at,claimed_at,created_at);
