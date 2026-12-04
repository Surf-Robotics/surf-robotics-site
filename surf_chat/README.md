# Add member chat to the Surf Robotics website

Copy this entire `surf_chat/` folder into the website repository next to its
existing `app/`, `migrations/`, `requirements.txt`, and `wsgi.py` files.

```sh
pip install -r requirements.txt -r surf_chat/requirements.txt
uvicorn surf_chat.asgi:app --host 0.0.0.0 --port 8000 --workers 1
```

The ASGI entry point calls the existing website's `app.create_app()` factory,
serves that Flask app at its existing URLs, and adds chat at `/chat/`. Use the
Uvicorn command as the website server command so WebSockets are supported.

Chat uses the website's actual session interface, cookie name, signing key,
cookie settings, session lifetime, member database, and account version checks.
An enabled member who already signed in, including with Google, opens chat
immediately. The first visit creates a chat profile automatically. Existing
profiles linked to the website member ID retain their history. First-time
members choose a display name before posting and can upload a profile picture.
Members can change their display name, picture and chat ID in Settings.

The chat uses the website's actual `base.html`, navigation and stylesheet when
attached to Flask. There is one site logo/title in the navigation. The portable
standalone preview includes a fallback website shell.

## Team workspace

The four default channels are `#general`, `#hardware`, `#software` and
`#outreach`. Public channels automatically include every enabled website
member, including new members. Public means the entire signed-in team;
anonymous visitors have no channel, search, file or roster access.

Any member can create public or private channels. Private channels and group
DMs include only invited participants. Any participant can invite or remove
another participant, including the owner. Removing the owner transfers
ownership to a remaining participant. Public channels always include the
entire team and do not allow individual removal or leaving.

DMs support one or more recipients. Replies open a separate thread and stay
out of the channel timeline. Messages support bold, underline, italics,
strikethrough, text colors, labelled links, bullet/dash/numbered lists and
language-labelled code blocks. Rich HTML is sanitized on the server.

The smile button opens 15 Surf Robotics emojis and 68 everyday emojis, with
search, Surf/Everyday filters and member-specific recent choices saved in this
browser. The same picker works in the main composer, thread replies, edits,
and the floating message toolbar's Add reaction button. Surf artwork uses
portable shortcodes such as `:surf_bot:`, `:surf_wave:` and `:surf_print:`;
members can also type these directly. Shortcodes inside code blocks and links
remain literal. Custom reactions use the same stored message reaction records.

Enter/Return sends a message by default; Shift+Enter starts a new line.
In Settings → Messages, members can make Enter start a new line instead.
Ctrl+Enter or Cmd+Enter sends in either mode. This preference is saved with
the member's profile and applies to channel messages and thread replies.

Unsent text and formatting save automatically in this browser, separately for
each member, conversation and thread. Drafts restore when switching chats or
reloading, and clear after a successful send or schedule. Failed sends retain
the draft. Selected files stay attached while navigating the open page; after
reloading, a reminder requires reattaching the file or explicitly removing it
before sending. If browser storage is unavailable, drafts remain in the open
tab and the status indicates that limitation.

Drag the divider beside the conversation list to resize it. A second divider
resizes the thread pane when both panes fit. Widths are remembered per member
in this browser. Focus a divider and use the arrow keys, Home or End to resize;
double-click it or press Enter to restore its default width. Narrow screens
keep the single-pane mobile layout.

Search covers the current conversation or all conversations the member can
access, with message/file-name text and local date/time filters. Replies are
included. Removed private participants immediately lose history, search and
attachment access.

Any file format can be attached and downloaded, up to 1 GB per message by
default. Files **over 25 MB** show a warning before sending and are automatically
deleted **14 days after upload**. Their message text and file metadata remain,
with an expired-file label. Smaller files do not expire. Supported images,
PDFs, browser-supported audio/video and text/code have previews. HTML and SVG
are previewed as escaped text. Other formats offer downloads. Profile
pictures support PNG, JPEG, GIF and WebP up to 5 MB.

Expiry is enforced on downloads and previews, and a background worker removes
expired bytes, including after server restarts. Large scheduled attachments
use the original upload deadline; choose a send time before that deadline.
An attachment that expires while queued fails its scheduled delivery.

Schedule channel messages or thread replies from either composer. The outbox
shows queued, sent and failed messages and supports changing the send time or
cancelling. Schedules persist in SQLite and run in the ASGI lifespan worker,
even with the browser closed. The server must be running; overdue queued
messages are processed when it restarts. Delivery rechecks membership,
website account version, posting permissions and thread existence.
Revoked messages fail rather than sending. Temporary
website database outages leave messages queued for retry. Queue delivery is
transactional to prevent duplicates.

The sign-in button visits the existing `/team` login page and returns to chat
after a successful website sign-in. Signing out from either app revokes the
shared session for chat. CSRF checks use the website session token. Chat admin
metrics use the website administrator session at `/admin`; website password
and account recovery remain with the website.

## Surf Chat desktop app

The Windows and macOS clients in [`desktop/`](../desktop/README.md) open `/chat/?desktop=1`
in a dedicated browser app window (Edge, or Chrome on Mac). Desktop mode removes website navigation and
footers, uses the name Surf Chat, and returns successful website sign-ins directly
to chat. Its saved login and drafts use a separate browser profile. Deploy these
server changes before distributing the executable. The ordinary `/chat/` website
view retains the shared website layout.

By default, chat records and uploads live in `DATA_DIR/chat/`, inside the
website's existing persistent data directory. Include that directory in your
backups. Set `CHAT_DATA_DIR` to preserve an existing chat data directory when
migrating a previous installation.

Optional settings:

- `CHAT_MAX_FILE_MB=1024`: maximum attachment size in MB (minimum 25).
  Configure the reverse proxy's request-size limit to allow that size plus
  multipart overhead. The supplied nginx snippet allows the default 1 GB.
- `CHAT_SITE_ORIGIN=https://www.surfbots.org` (the production default).
- `CHAT_MODERATOR_MEMBER_IDS`: comma-separated website member IDs for team
  moderators. These IDs stay stable when display names or chat IDs change.
- `CHAT_MODERATOR_USER_IDS`: existing chat IDs for moderators, if preferred.
- `FORWARDED_ALLOW_IPS`: the trusted reverse proxy's IP/CIDR, as seen by Uvicorn.

Keep the website's existing persistent volume and HTTPS domain route. Use one
Uvicorn worker for live messaging and website/chat logout propagation. Existing
Google callback URLs continue pointing to the website's original endpoints.

For local HTTP, set `SURF_COOKIE_SECURE=0` and
`CHAT_SITE_ORIGIN=http://localhost:8000` before starting the combined app.
Use `SURF_COOKIE_SECURE=1` for production HTTPS.
