CREATE TABLE blog_comment_replies (
 id TEXT PRIMARY KEY,
 comment_id TEXT NOT NULL REFERENCES blog_comments(id) ON DELETE CASCADE,
 body TEXT NOT NULL,
 created_by TEXT NOT NULL,
 created_at TEXT NOT NULL
);
CREATE INDEX blog_comment_replies_comment_date ON blog_comment_replies(comment_id, created_at, id);
