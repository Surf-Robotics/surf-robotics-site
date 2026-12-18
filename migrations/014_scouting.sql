CREATE TABLE scouting_groups (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    event_date TEXT NOT NULL,
    instructions TEXT NOT NULL DEFAULT '',
    questions TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);
CREATE TABLE scouting_responses (
    id TEXT PRIMARY KEY,
    group_id TEXT NOT NULL REFERENCES scouting_groups(id) ON DELETE CASCADE,
    team_number TEXT NOT NULL,
    team_name TEXT NOT NULL,
    submitted_at TEXT NOT NULL,
    questions TEXT NOT NULL,
    answers TEXT NOT NULL
);
CREATE INDEX scouting_response_teams ON scouting_responses(group_id, team_number, submitted_at);
CREATE TABLE scouting_handoffs (
    token_hash TEXT PRIMARY KEY,
    group_id TEXT NOT NULL REFERENCES scouting_groups(id) ON DELETE CASCADE,
    expires_at INTEGER NOT NULL
);
