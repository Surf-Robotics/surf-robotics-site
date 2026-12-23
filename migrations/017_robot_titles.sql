-- Rename known builds without changing their IDs, media or custom titles.
WITH names(old_title, new_title) AS (
    VALUES
        ('Starter Bot', 'SURF V0'),
        ('Starter Bot (Little Surf)', 'SURF V0'),
        ('SURF 1.0', 'SURF V1'),
        ('Surf 2', 'SURF V2'),
        ('Surf v1.6', 'SURF V2'),
        ('Surf v3', 'SURF V3'),
        ('Unnamed Robot v3.5', 'SURF V3'),
        ('Surf v4', 'SURF V4'),
        ('Introducing SURF 4.0!', 'SURF V4')
)
UPDATE robots
SET payload = json_set(payload, '$.title', names.new_title)
FROM names
WHERE json_extract(payload, '$.title') = names.old_title;
