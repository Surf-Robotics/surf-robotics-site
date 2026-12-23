UPDATE pages
SET payload = json_set(pages.payload, fact.fullkey || '.text', 'Bay Area'),
    version = pages.version + 1
FROM pages AS about, json_each(about.payload, '$.story_facts') AS fact
WHERE pages.slug = 'about' AND about.slug = pages.slug
  AND json_extract(fact.value, '$.text') = 'Coastal CA';
