CREATE TABLE blog_comments (
 id TEXT PRIMARY KEY,
 post_id TEXT NOT NULL REFERENCES posts(id) ON DELETE CASCADE,
 display_name TEXT NOT NULL,
 body TEXT NOT NULL,
 created_at TEXT NOT NULL
);
CREATE INDEX blog_comments_post_date ON blog_comments(post_id, created_at, id);
CREATE TABLE blog_comment_limits (
 ip_hash TEXT PRIMARY KEY,
 window_started INTEGER NOT NULL,
 attempts INTEGER NOT NULL,
 last_attempt INTEGER NOT NULL
);
