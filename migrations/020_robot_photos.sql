-- Append each photo to its existing build without replacing other media.
WITH photos(title, url, alt, caption) AS (
    VALUES
        ('SURF V3.6-v3.8', '/static/robots/surf-v3-8.jpg',
         'SURF V3.8 beside colorful practice balls on the field', 'SURF V3.8'),
        ('SURF Unnamed Robot v3-v3.5', '/static/robots/surf-v3-5.jpg',
         'SURF V3.5 with a blue ball intake facing a row of practice balls', 'SURF V3.5')
)
UPDATE robots
SET payload = json_set(payload, '$.media',
    json_insert(coalesce(json_extract(payload, '$.media'), '[]'), '$[#]',
                json_object('type', 'image/jpeg', 'url', photos.url,
                            'name', photos.alt, 'caption', photos.caption)))
FROM photos
WHERE json_extract(payload, '$.title') = photos.title
  AND NOT EXISTS (SELECT 1 FROM json_each(payload, '$.media') AS item
                  WHERE json_extract(item.value, '$.url') = photos.url);
