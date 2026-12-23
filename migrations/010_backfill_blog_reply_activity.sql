DELETE FROM member_activity
WHERE action='blog_comment_replied'
  AND EXISTS (
    SELECT 1 FROM blog_comment_replies AS r
    WHERE lower(r.created_by)=lower(member_activity.actor)
      AND datetime(r.created_at)=datetime(member_activity.created_at)
  );
INSERT INTO member_activity(actor,action,target,details,created_at)
SELECT r.created_by, 'blog_comment_replied', COALESCE(p.title, 'Blog post'),
       'Reply to ' || c.display_name || ': ' || r.body, r.created_at
FROM blog_comment_replies AS r
JOIN blog_comments AS c ON c.id=r.comment_id
LEFT JOIN posts AS p ON p.id=c.post_id;
