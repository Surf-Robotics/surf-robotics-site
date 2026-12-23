-- Update only the original descriptions from the public site and legacy import.
-- Keep editor changes, media, IDs and display order intact.
WITH descriptions(version, body) AS (
    VALUES
        (0, 'Problem: Wheel axles kept slipping out during assembly.

Change: We secured the wheels with screws.

Result: Loose axles → wheels held in place for drive testing.'),
        (1, 'Problem: We needed a drive base we could modify as we tested new mechanisms.

Change: We kept parts of the kit drivetrain and customized the layout.

Result: Fixed kit layout → a drive base we could adapt for new prototypes.'),
        (2, 'Problem: Drivers had to turn the robot to line up with objects beside it.

Change: We fitted mecanum wheels and rewrote the drive controls.

Result: Turn and drive forward → slide sideways while facing the target.'),
        (3, 'Problem: Our first intake sometimes threw balls back out instead of pulling them up the ramp.

Change: We added side guides and a barrier to the ramp and shortened the rubber tubes so they cleared it.

Result: Balls bouncing out → balls rolling up the ramp into the transfer.'),
        (4, 'Problem: Our prototype shooter sent pollen all the way to the ceiling.

Change: We curved the shooter hood more sharply to bring the launch angle down and rebuilt the intake and transfer to feed the shooter.

Result: Shots hitting the ceiling → a lower shot trajectory. We placed second at our first meet.'),
        (5, 'Problem: A collision damaged the shooter. The side plates left too little room for a rear guard within the size limit.

Change: We narrowed the side plates, moved the transfer rollers apart to clear the flywheel and fitted a 5 mm polycarbonate guard.

Result: Exposed shooter → rear protection that fit within the size limit.'),
        (6, 'Problem: With the shooter fixed in place, drivers had to turn the entire robot to aim.

Change: We mounted the shooter on our first working turret.

Result: Turning the whole chassis → aiming the shooter independently of the drivetrain.')
), originals(title, body, version) AS (
    VALUES
        ('Starter Bot', 'Our first go at building our robot, this robot served us well and received numerous upgrades. The robot was torn down in summer 2026.', 0),
        ('SURF 1.0', 'Built from a semi-custom drivetrain, this robot paved the way for future innovations.', 1),
        ('Surf 2', 'A robot that was used until summer 2026. Many new and radical ideas were prototyped on it. This robot directly led to the success of the Surf Robot 3', 2),
        ('Surf v3', 'This robot had our first custom intake.', 3),
        ('Surf v4', 'SURF 4.0 combines a redesigned shooter, transfer and intake with a drivetrain featuring MAX™ protection. We refined this robot for our first competition.', 4),
        ('SURF V5', 'Breaking free from the traditional principles of a robot, SURF V5 introduced a simpler, more elegant ball path; resulting in more refined and reliable shooting. It continued to have MAX protection, but had a more sleek design.', 5),
        ('SURF V6', 'Featuring our first ever working turret, this robot will be a huge step up. Stay tuned for updates!', 6),
        ('Starter Bot (Little Surf)', 'Our first go at building our robot, this robot served us well and received numerous upgrades. The robot was torn down in summer 2026.', 0),
        ('Surf v1.6', 'A robot that was used until summer 2026. Many new and radical ideas were prototyped on it. This robot directly led to the success of the legendary unnamed robot v3.5.', 2),
        ('Unnamed Robot v3.5', 'This robot has been discontinued, deprecated, and dismantled. Please check out SURF 4.0.', 3),
        ('Introducing SURF 4.0!', 'We are excited to introduce a redesigned shooter, transfer, and intake; paired with a state-of-the-art drivetrain featuring MAX™ protection.', 4)
)
UPDATE robots
SET payload = json_set(payload, '$.description', descriptions.body)
FROM originals JOIN descriptions USING (version)
WHERE json_extract(payload, '$.title') = originals.title
  AND trim(json_extract(payload, '$.description')) = originals.body;
