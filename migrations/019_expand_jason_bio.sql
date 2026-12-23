-- Preserve any subsequent edits made in the About page editor.
UPDATE pages
SET payload = json_set(pages.payload, member.fullkey || '.bio',
    'Jason is an eighth grader at Sam H. Lawson Middle School and a hardware designer for SURF Robotics. He used Onshape to design the robot’s drivetrain and shooter. What excites Jason most about designing and building the robot is seeing a part he modeled on screen come to life in the workshop. He looks forward to working with his teammates to build and test the next version, figure out what could work better, and take those ideas back to Onshape.'),
    version = pages.version + 1
FROM pages AS about, json_each(about.payload, '$.team_members') AS member
WHERE pages.slug = 'about' AND about.slug = pages.slug
  AND json_extract(member.value, '$.name') = 'Jason Wang'
  AND json_extract(member.value, '$.bio') = 'Jason is an eighth grader at Sam H. Lawson Middle School and a hardware designer for SURF Robotics. He used Onshape to design the drivetrain that moves the robot across the field and the shooter that launches balls into the goal.';
