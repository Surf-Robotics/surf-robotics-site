# Surf Robotics

See the [static site README](README-static.md) for the original site and preview instructions.

The local launcher and Docker image serve the website and member chat together
through `surf_chat.asgi:app`. Member chat is at `/chat/` and uses the existing
website login, including Google sign-in. Chat records and uploads are stored in
`data/chat/`; include this directory in backups alongside the website data.
See [chat integration details](surf_chat/README.md).

The Windows and macOS desktop client, **Surf Chat**, connects to this same live service
in a dedicated chat window. See [desktop setup and build instructions](desktop/README.md).
Visitors can get either platform at `/surf-chat`; each download has a confirmation
page. Versioned release files are included in `app/releases/` for deployment.

Flask + Python sqlite3, with Jinja page layouts and vanilla JavaScript. The live
website stores all editable content, accounts, form responses, and saved
whiteboards in `data/site.sqlite3`. Uploaded and imported media live in
`data/assets/`. A persistent session signing secret is generated in
`data/secrets.json`.

## Project layout

- `app/`: Flask factory, routes, authentication, storage, media, and editors.
- `app/templates/`: shared navigation/footer and page templates.
- `app/static/`: CSS and JavaScript.
- `migrations/`: numbered SQL schema migrations, applied once at startup.
- `tests/`: Flask migration, access control, editing, and backup/restore checks.
- `data/`: all live application data; ignored by Git and Docker builds.
- `manage.py`: import, consistent backup, and restore commands.
- `legacy/`: archived site files and original migration sources.

The original HTML, JSON, media, and unused scripts are archived in `legacy/`.
Original private JSON files and migration development artifacts are under
`legacy/.private/`, which is ignored by Git. Flask reads the live database in
`data/` after migration. Edit pages through the member editors or edit templates
under `app/templates/`. Editing an archived file does not change the live site.
The Docker build excludes `legacy/` and copies only application code, templates,
static code, and SQL migrations.

## Run locally on Windows

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python manage.py migrate --source legacy
.\.venv\Scripts\python localhost.py
```

Open http://127.0.0.1:8000. `run_localhost.bat` uses the virtual environment when
present. On Linux, use Flask's local development command or the Docker image.
The import command requires the original source files, preserves record IDs,
and can be repeated without creating duplicates. It refuses to merge into an
already populated database. Existing files are never deleted by the importer.
The original private account data is needed to migrate existing member logins.
Both import commands default to the project's `legacy/` directory. Import is
needed only when creating a database from the archived site; normal startup
uses the existing database in `data/`.

## Google member sign-in

Configure a Google OAuth web client and set `GOOGLE_CLIENT_ID` in Coolify.
Set `GOOGLE_REDIRECT_URI` to `https://www.surfbots.org/auth/google/callback` (this
is also the default). In Google Cloud, add `https://www.surfbots.org` as an
authorized JavaScript origin and the callback URL as an authorized redirect
URI. The member page uses Google's Identity Services rendered button and
verifies its ID token on the server; a client secret is not required. Google
sign-in still requires the email to match an enabled member account in the
site database.

For an empty installation, create an administrator password interactively:

```powershell
.\.venv\Scripts\python -m flask --app app:create_app set-admin-password
```

The administrator console is `/admin`, with no link from the public or members
pages. It uses the existing administrator password. The old
`/admin-password-setter` address opens the console's member management section.
Member passwords use salted scrypt hashes. Imported SHA-256
passwords are upgraded after a successful login; resetting a password or
deleting an account revokes that member's sessions. Administrators can only
reset member passwords to the fixed temporary password; members can change
their own password after signing in. Administrator password changes through
the command revoke administrator sessions.

## Administrator console

Open http://127.0.0.1:8000/admin locally, or `/admin` on your deployed domain.
Only the separate administrator login grants access to these tools; member
sign-in does not grant administrator access.

- **Overview:** member and content totals, backup totals, and recent actions.
- **Members:** create accounts, update emails, reset passwords to the fixed
  temporary password,
  disable/enable accounts, revoke sessions, and delete accounts.
- **Backups:** create and download a standalone SQLite snapshot or a full
  website archive, and remove old server backups.
- **System:** storage totals, database integrity/relationship checks, missing
  media detection, and optional file checksum verification.
- **Security:** change the administrator password and sign out all members.
  These actions require the current administrator password.
- **Activity:** the latest administrator account, backup, and system actions.

Disabling an account preserves its password and saved whiteboard while
immediately blocking sign-in and existing sessions. Enabling an account still
requires a password to be set. Deleting an account also deletes its personal
whiteboard. Account changes are recorded without password values or hashes.

Console-created backups are stored in `data/backups/`, which corresponds to
`/opt/surfbots/backups/` on the VPS. Download copies to independent storage.
Full archives include SQLite, assets, and the signing secret; database-only
snapshots exclude media and the signing secret. Full archives exclude older
backup archives to avoid recursive growth. Restoring remains an explicit
operation into a new empty folder using the verified restore command below.

## Coolify and the physical VPS directory

**The physical persistent directory is `/opt/surfbots`.** The container sees
this same directory as `/app/data`:

| VPS file or directory | Container path |
| --- | --- |
| `/opt/surfbots/site.sqlite3` | `/app/data/site.sqlite3` |
| `/opt/surfbots/assets/` | `/app/data/assets/` |
| `/opt/surfbots/secrets.json` | `/app/data/secrets.json` |

Use `compose.coolify.yaml` as the Docker Compose file in Coolify. It builds the
Dockerfile, runs Gunicorn on container port 8000, and binds
`/opt/surfbots:/app/data`. Alternatively, use the Dockerfile build pack and add
that same directory mount in Coolify. Configure the service domain(s) for port
8000 and let Coolify terminate HTTPS. Only the proxy should expose the app.

Prepare the directory on the VPS before deployment:

```sh
sudo install -d -m 750 -o 10001 -g 10001 /opt/surfbots
```

The prepared local backup is `backups/surfbots-ready.tar.gz`. Transfer it to
the VPS and, while the application is stopped, extract its `data/` contents
into that directory:

```sh
sudo tar -xzf surfbots-ready.tar.gz -C /opt/surfbots --strip-components=1
sudo chown -R 10001:10001 /opt/surfbots
sudo chmod 600 /opt/surfbots/secrets.json
```

Only extract a backup you created/trust. For verified checksums and archive
validation, use `manage.py restore` into a new empty directory first. If using
SFTP to transfer the local `data/` directory instead, stop the local app for the
copy, copy the directory's contents, and ensure the container's user 10001 can
write the directory and files. Mount the entire directory, including SQLite's
journal files, not only the database file. Use local disk storage on this VPS.

Compose sets `SURF_TRUST_PROXY=1` and `SURF_COOKIE_SECURE=1` for Coolify HTTPS.
For a Dockerfile deployment, set these variables yourself. Keep these disabled
for plain HTTP local development. `SURF_DATA_DIR` overrides the data directory
for local development, testing, or other deployment arrangements.

`GEMINI_API_KEY` and `GEMINI_MODEL` are optional private environment variables;
configure them in your deployment's secret/environment settings, not in source
files. Without them, the editable AI page is available but requests report that
Surf AI is not available. Configured AI requests require member sign-in and go
through Flask; no API key is sent to the browser. Retain these external service
settings separately from the website data backup. Rotate any Gemini key that
has been committed or shared.

Public blog comments appear immediately after submission. Signed-in members can
remove comments from the blog editor.

GitHub push and Coolify deployment are separate actions; this restructuring
does not perform either action.

## Website editing

`/team` links to `/site-editor` and `/media-library`. Home, About, Blog, Robots,
Season, Outreach, Members, AI copy, navigation, footer, and outreach form
introductions/messages can be edited. Page drafts can be previewed before
publishing. Blog posts retain their search/filtering, weekday display, and
photo/video previews. The season editor creates separate seasons and selects
which one is active, preserving previous records.

Existing clean URLs and `.html` aliases are supported. `/blog` is the public
blog on the main domain; on `team.surfbots.org` it opens the member editor.
The editor is also always available at `/blog/edit`. Outreach forms remain at
`/outreach/reach-out`, `/outreach/join`, and `/outreach/request-address`.

The materials spreadsheet defaults order status to **No**, supports **Yes**,
**No**, **Out of stock**, and **Declined**, and highlights declined rows.
Outreach responses and account details require authentication. The data
folder is never served as a static directory. Uploaded draft media is private
until published; media still referenced by content cannot be deleted.
Imported media retains compatibility aliases for existing links.

The website keeps original uploaded photos and serves smaller display copies,
with a maximum dimension of 2,048 pixels and a target of 2 MB per photo. New
uploads are prepared immediately; older photos are prepared on their first
request and cached for later visits. Small photos and animated images are left
intact. The media library provides an **Open original** link for images. Image
copies are a disposable cache and can be regenerated from the originals.

The whiteboard saves to each member's account in SQLite. It offers an import
button when a drawing from the old browser storage is found. Concurrent changes
from another tab produce a conflict message instead of overwriting the board.
Whiteboards remain personal; this version does not add live shared drawing.
External embeds, such as YouTube, remain links rather than local video files.

## Competition scouting

On Members Only, open **Outreach → Open outreach menu** and choose
**Outreach responses** or **Outreach scouting form**. The scouting page contains
the form creation tools, saved groups, results, and team profiles. Create a form group
with a competition name and date. Each new group includes team number and name,
autonomous and teleop tips, flower intake, CAD use, pollen/nectar capabilities,
an autonomous description and rating, and comments. **Edit form** supports new
questions, deletion, reordering, answer types, choice options, help comments,
required fields, and section headings. Team number and name remain required.
Existing responses keep a snapshot of their original questions.

**Start team handoff & log out** revokes the member's existing login sessions
(including other devices) and creates an eight-hour, submission-only session
for that form group. Choose **Enter fullscreen and begin** on the handoff screen;
the browser must support the Fullscreen API. Submission stays in fullscreen,
shows confirmation, and offers **Next team** with a cleared form. Press **Esc**
to exit fullscreen, revoke the handoff, and return to sign-in. Fullscreen controls
presentation; server-side logout and authorization protect member data.

The scouting page shows overall statistics, groups sorted by competition date
(newest first), and profiles combined by numeric FTC team number. Group results
show all answers and allow individual response deletion. Deleting a group
also deletes its responses and handoffs. Numeric statistics average all answers,
including repeat responses from the same team. Scouting data is stored in
SQLite and included in normal database backups.

## Backup and restore

The included `backups/surfbots-ready.tar.gz` was restored and checked locally.
It contains the migrated website state, including private account data. Keep
it private. For a manual folder backup, stop the application and copy all of its data
directory. For a consistent backup with the site still readable:

```powershell
.\.venv\Scripts\python manage.py backup --output backups/surfbots-initial.tar.gz
```

The command pauses application writes/uploads, snapshots SQLite through its
backup API, copies media and the signing secret, and includes checksums. Store
backup archives outside the live data folder and keep a copy off the VPS.
Inside the container, use `python manage.py backup --output /tmp/backup.tar.gz`
and transfer that file out before the container is replaced.

Restore into a **new, empty directory**:

```powershell
.\.venv\Scripts\python manage.py restore backups/surfbots-initial.tar.gz --destination backups/restored-data
```

Restore validates paths, checksums, database integrity, foreign keys, and media
files. It refuses to overwrite an existing nonempty directory. Stop the app,
then point `SURF_DATA_DIR` or the Coolify mount at the restored directory. Use
the matching application revision when restoring older schema versions. Code
comes from Git; all local website state comes from the data backup. Coolify's
domain/TLS configuration and external service credentials are separate.

## Checks

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest -q
```

The tests use temporary databases and synthetic private accounts/responses.
They do not edit the live local database. Original custom HTTP server tests
were replaced by Flask integration tests; their local copies are retained
under `legacy/.private/pre-flask/`.

Optional desktop/mobile browser checks for the admin console:

```powershell
.\.venv\Scripts\python -m playwright install chromium
.\.venv\Scripts\python tests/admin_browser.py
```

The browser check creates a temporary website with synthetic accounts. It
checks the console pages, member search and disabling, backup downloads, and
system checks without changing the live website data.

Run the scouting browser regression check after installing Chromium:

```powershell
.\.venv\Scripts\python tests/scouting_browser.py
```

It uses synthetic data to exercise question editing, mobile/desktop layouts,
handoff logout across tabs, real fullscreen entry/exit, validation, submission
confirmation, the next-team reset, sign-in, team profiles, and deletion.

### Public season features

The first SURF V5 photo appears beside the headline, falling back to the first homepage image. The homepage features the highest robot version. The Robot page lists numbered builds newest first, followed by unnumbered builds, and the photo gallery uses images attached to those robot entries. A statistic labelled `Robots` displays the robot version count. Use `Outreach Hours` for the number shared with Outreach. Season highlights come from competition entries with a result or award.

In Site Editor → Navigation & footer → Livestream, set the event date, optional Pacific start time and optional 11-character YouTube video ID. The day countdown uses Pacific dates. Select Live when the stream starts and Ended when it finishes. The site stops displaying the live link after the event date. The replay ID is for a public recording. A viewer session is required for the team's live link on SurfBots. Public YouTube videos remain accessible on YouTube.

The resource center at `/resources` renders the team's binary STL directly in a canvas and keeps the download available without JavaScript. To add Chinese translations for new headings and descriptions, update `app/static/zh-CN.json`.

### Livestream reminders

Visitors can use **Remind me** on Live & Media. Sign-in alone does not subscribe a viewer. A viewer can use the same Google account to edit preferences or cancel them at `/live-media#reminders`. A signed browser session stores an encrypted Google address temporarily. Opting in stores an encrypted address and a Google account identifier digest in the website database. Protect the existing website secret and backups. Changing the session secret invalidates access to existing encrypted addresses. The worker removes one-event subscriptions seven days after the event. Recurring preferences remain until cancelled.

Site Editor → Navigation, livestream & footer shows the current subscriber, future competition and sent counts. The event name and date identify a competition. Set the Pacific start time before timed alerts are due, and mark Live only when broadcasting. Set Ended when finished. Only recurring subscriptions carry over to a new event.

Google Calendar and calendar downloads work without SMTP. Without a start time they use an all-day placeholder with no timed alarms. Once a start time is known they reserve one hour and state that the end time is unconfirmed. Download a new copy after changes. A signed-in viewer's timed preferences are included as display alarms in the timed .ics download. Google Calendar uses the visitor's calendar defaults.

To enable email, configure these private environment variables on the Coolify website service and redeploy. Use an SMTP account supporting implicit TLS on port 465.

- `SURF_SMTP_HOST` is the hostname.
- `SURF_SMTP_USER` and `SURF_SMTP_PASSWORD` are the service credentials.
- `SURF_SMTP_FROM` is the approved sender address.

The combined Uvicorn service starts the reminder worker. It checks for due alerts every 30 seconds when configured. The worker skips elapsed alert times, retries failed submissions within a five-minute window, and records SMTP acceptance separately for each event, viewer and timing. Live alerts depend on the editor's Live status. Verify delivery on a staging copy using a test mailbox before enabling production mail. The CMS count records SMTP acceptance, which does not guarantee inbox delivery.


### Workshop registration and event updates

The outreach calendar and registration form use the same workshop schedule. Team members can add, edit, or cancel events and view registrants from **Members Only > Outreach > Manage workshops**. Changes to existing events queue an email to registered families. Registrants can sign in from Members Only to see their own workshop details or cancel their registration. Their accounts do not grant team editing access.

Workshop registration requires the SMTP settings listed above. The combined Uvicorn service runs the mail worker; a standalone Flask/WSGI process does not send queued emails. The worker retries failed messages, and SMTP acceptance does not guarantee inbox delivery. Set `SURF_PUBLIC_URL` to the canonical HTTPS site origin if it differs from `https://www.surfbots.org`; verification links use this trusted setting rather than the incoming Host header. A registrant sets a password and then must open the emailed verification link in the same browser within 24 hours to complete registration. Google sign-in uses the same `GOOGLE_CLIENT_ID` and callback already configured for team members; registrants sign in using their verified registration email address.

### Page content and sections

In **Members Only → Website editor → Page content and sections**, choose a page to edit its displayed copy, link destinations, media addresses, and page sections. Save a draft and use **Preview saved draft** before publishing. Existing sections can be hidden, removed completely, or moved within their page area; custom sections can contain formatted text and an item from the media library. Hidden sections remain in the page source so scripts can still initialize; choose **Remove section completely** to omit their contents from the page. Published media is protected from deletion while it is in use; draft media remains private.

The related editors still manage structured content, including blog posts, robot and season records, workshop events, navigation, and member information. **Outreach form text** also lets editors add, remove, and reorder form questions; each form keeps a required email question. Form actions, authentication, and application logic remain part of the application rather than editable page content. New custom copy can be added to `app/static/zh-CN.json` when a Chinese translation is needed.
