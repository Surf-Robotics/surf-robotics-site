-- Only replace the published wording we reviewed, leaving newer edits intact.
WITH original(bio) AS (
    VALUES
        ('Jason is an 8th grader from Sam H. Lawson Middle School. He is a hardware designer who made systems such as the shooter and the drivetrain using CAD software like Onshape.'),
        ('Jason enjoys making hardware and building the robot. He has experience coding with languages like C and is learning Java.')
)
UPDATE pages
SET payload = json_set(pages.payload, member.fullkey || '.bio',
    'Jason is an eighth grader at Sam H. Lawson Middle School and a hardware designer for SURF Robotics. He used Onshape to design the drivetrain that moves the robot across the field and the shooter that launches balls into the goal.'),
    version = pages.version + 1
FROM pages AS about, json_each(about.payload, '$.team_members') AS member
WHERE pages.slug = 'about' AND about.slug = pages.slug
  AND json_extract(member.value, '$.name') = 'Jason Wang'
  AND trim(json_extract(member.value, '$.bio')) IN (SELECT bio FROM original);
