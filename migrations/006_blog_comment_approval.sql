ALTER TABLE blog_comments
 ADD COLUMN status TEXT NOT NULL DEFAULT 'approved'
 CHECK(status IN ('pending','approved'));
CREATE INDEX blog_comments_status_date ON blog_comments(status, created_at, id);
