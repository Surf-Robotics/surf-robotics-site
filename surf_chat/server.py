"""Surf Robotics Members Chat: a small, self-hosted chat server."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
import uuid
from collections import defaultdict
from contextlib import closing, asynccontextmanager, suppress
from html import escape
from pathlib import Path
from urllib.parse import urlparse

from fastapi import Depends, FastAPI, File, Form, HTTPException, Query, Request, Response, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .auth import SurfSessionAuth
from .team import TeamFeatures
from .formatting import preview_kind


ROOT = Path(__file__).resolve().parent
STATIC_DIR = ROOT / "static"
CUSTOM_EMOJI_CODES = frozenset(item["shortcode"] for item in json.loads(
    (STATIC_DIR / "emoji-catalog.json").read_text(encoding="utf-8"))["custom"])
USER_ID_RE = re.compile(r"^[a-zA-Z0-9_]{3,24}$")


class MemberRoleInput(BaseModel):
    role: str


class PinInput(BaseModel):
    pinned: bool


class SettingsInput(BaseModel):
    allow_anonymous_name: bool
    theme: str
    accent_color: str
    enter_to_send: bool | None = None


class ProfileInput(BaseModel):
    username: str
    user_id: str




def now() -> int:
    return int(time.time())


def image_type(header: bytes) -> str | None:
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "image/webp"
    return None


def public_user(row: sqlite3.Row) -> dict:
    complete = bool(row['profile_complete']) if 'profile_complete' in row.keys() else True
    return {"id": row["id"], "user_id": row["user_id"], "username": row["username"] if complete else 'Team member',
            "profile_complete": complete,
            "has_avatar": bool(row["avatar_path"]) if "avatar_path" in row.keys() else False}


class SocketManager:
    def __init__(self) -> None:
        self.connections: dict[int, set[WebSocket]] = defaultdict(set)
        self.typing: dict[tuple[int, int], tuple[str, int]] = {}
        self.authorize = None

    async def send_to(self, user_ids: list[int], payload: dict) -> None:
        for user_id in set(user_ids):
            for socket in list(self.connections.get(user_id, ())):
                try:
                    if self.authorize and not await asyncio.to_thread(self.authorize, user_id, socket):
                        await socket.close(code=1008)
                        self.connections[user_id].discard(socket)
                        continue
                    await socket.send_json(payload)
                except Exception:
                    self.connections[user_id].discard(socket)

    async def disconnect_user(self, user_id: int) -> None:
        for socket in list(self.connections.get(user_id, ())):
            try:
                await socket.close(code=1000)
            except Exception:
                pass
        self.connections.pop(user_id, None)


def create_app(data_dir: str | Path | None = None, member_database: str | Path | None = None,
               base_path: str | None = None, website_app=None) -> FastAPI:
    base_path = (base_path if base_path is not None else os.environ.get("CHAT_BASE_PATH", "")).rstrip("/")
    if not re.fullmatch(r"(?:/[A-Za-z0-9_-]+)*", base_path):
        raise ValueError("CHAT_BASE_PATH must be empty or a URL path such as /chat.")
    site_origin = os.environ.get("CHAT_SITE_ORIGIN", "https://www.surfbots.org").rstrip("/")
    max_file_mb = int(os.environ.get('CHAT_MAX_FILE_MB', '1024'))
    if max_file_mb < 25:
        raise ValueError('CHAT_MAX_FILE_MB must be at least 25.')
    max_file_bytes = max_file_mb * 1024 * 1024
    upload_policy = {'max_file_bytes':max_file_bytes}
    parsed_origin = urlparse(site_origin)
    if parsed_origin.scheme not in ("http", "https") or not parsed_origin.netloc or parsed_origin.path or parsed_origin.query or parsed_origin.fragment:
        raise ValueError("CHAT_SITE_ORIGIN must be an HTTP or HTTPS origin without a path.")

    def app_url(path: str) -> str:
        return base_path + path

    default_storage = Path(website_app.config["DATA_DIR"]) / "chat" if website_app else ROOT.parent / "data"
    storage = Path(data_dir or os.environ.get("CHAT_DATA_DIR", default_storage)).resolve()
    uploads = storage / "uploads"
    uploads.mkdir(parents=True, exist_ok=True)
    db_path = storage / "chat.sqlite3"
    sockets = SocketManager()
    membership = SurfSessionAuth(ROOT, member_database, website_app)

    def connect() -> sqlite3.Connection:
        # FastAPI may create a dependency in its worker pool and use it in an
        # async endpoint on the event loop. Each request still owns its connection.
        db = sqlite3.connect(db_path, timeout=20, check_same_thread=False)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA busy_timeout = 20000")
        return db

    with closing(connect()) as db:
        db.execute("PRAGMA journal_mode = WAL")
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                user_id TEXT NOT NULL UNIQUE COLLATE NOCASE,
                username TEXT NOT NULL,
                password_hash TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                allow_anonymous_name INTEGER NOT NULL DEFAULT 0,
                theme TEXT NOT NULL DEFAULT 'system',
                accent_color TEXT NOT NULL DEFAULT 'purple',
                enter_to_send INTEGER NOT NULL DEFAULT 1,
                avatar_path TEXT,
                avatar_type TEXT
            );
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL CHECK(kind IN ('direct', 'group')),
                name TEXT,
                is_public INTEGER NOT NULL DEFAULT 0,
                direct_key TEXT UNIQUE,
                created_by INTEGER NOT NULL REFERENCES users(id),
                created_at INTEGER NOT NULL,
                last_message_at INTEGER NOT NULL,
                avatar_path TEXT,
                avatar_type TEXT
            );
            CREATE TABLE IF NOT EXISTS members (
                conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                role TEXT NOT NULL DEFAULT 'member',
                joined_at INTEGER NOT NULL,
                last_read_message_id INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (conversation_id, user_id)
            );
            CREATE TABLE IF NOT EXISTS messages (
                id INTEGER PRIMARY KEY,
                conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                sender_id INTEGER NOT NULL REFERENCES users(id),
                body TEXT NOT NULL DEFAULT '',
                file_name TEXT,
                file_path TEXT,
                file_size INTEGER,
                file_type TEXT,
                reply_to_id INTEGER REFERENCES messages(id) ON DELETE SET NULL,
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS message_reactions (
                message_id INTEGER NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                emoji TEXT NOT NULL,
                PRIMARY KEY (message_id, user_id, emoji)
            );
            CREATE TABLE IF NOT EXISTS account_events (
                id INTEGER PRIMARY KEY,
                kind TEXT NOT NULL CHECK(kind IN ('created', 'deleted')),
                created_at INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS group_bans (
                conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                PRIMARY KEY (conversation_id, user_id)
            );
            CREATE INDEX IF NOT EXISTS idx_members_user ON members(user_id);
            CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id, id);
        """)
        user_columns = {row["name"] for row in db.execute("PRAGMA table_info(users)")}
        for column, definition in (
            ("allow_anonymous_name", "INTEGER NOT NULL DEFAULT 0"),
            ("theme", "TEXT NOT NULL DEFAULT 'system'"),
            ("accent_color", "TEXT NOT NULL DEFAULT 'purple'"),
            ("enter_to_send", "INTEGER NOT NULL DEFAULT 1"),
            ("avatar_path", "TEXT"),
            ("avatar_type", "TEXT"),
            ("site_member_id", "TEXT"),
            ("site_session_version", "TEXT"),
        ):
            if column not in user_columns:
                db.execute(f"ALTER TABLE users ADD COLUMN {column} {definition}")
        conversation_columns = {row["name"] for row in db.execute("PRAGMA table_info(conversations)")}
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_users_site_member ON users(site_member_id) WHERE site_member_id IS NOT NULL")
        for column, definition in (("avatar_path", "TEXT"), ("avatar_type", "TEXT"),
                                   ("description", "TEXT NOT NULL DEFAULT ''"),
                                   ("announcement_only", "INTEGER NOT NULL DEFAULT 0")):
            if column not in conversation_columns:
                db.execute(f"ALTER TABLE conversations ADD COLUMN {column} {definition}")
        message_columns = {row["name"] for row in db.execute("PRAGMA table_info(messages)")}
        if "reply_to_id" not in message_columns:
            db.execute("ALTER TABLE messages ADD COLUMN reply_to_id INTEGER REFERENCES messages(id) ON DELETE SET NULL")
        if "pinned" not in message_columns:
            db.execute("ALTER TABLE messages ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")
        if not db.execute("SELECT 1 FROM account_events LIMIT 1").fetchone():
            db.executemany("INSERT INTO account_events(kind, created_at) VALUES ('created', ?)",
                           [(row[0],) for row in db.execute("SELECT created_at FROM users").fetchall()])
        db.commit()

    @asynccontextmanager
    async def lifespan(application):
        workers = [asyncio.create_task(team.scheduler())]
        if website_app is not None and not website_app.testing:
            from app.reminders import scheduler as reminder_scheduler
            workers.append(asyncio.create_task(reminder_scheduler(website_app)))
            from app.workshops import scheduler as workshop_mail_scheduler
            workers.append(asyncio.create_task(workshop_mail_scheduler(website_app)))
        try:
            yield
        finally:
            for worker in workers:
                worker.cancel()
            for worker in workers:
                with suppress(asyncio.CancelledError):
                    await worker

    app = FastAPI(title="Surf Robotics Members Chat", docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan if not base_path or website_app is not None else None)
    asset_version = hashlib.sha256(b"".join(path.read_bytes() for path in sorted(STATIC_DIR.rglob("*")) if path.is_file())).hexdigest()[:12]
    app.state.db_path = db_path
    app.state.uploads_path = uploads
    app.state.membership = membership
    app.state.base_path = base_path
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    allowed_hosts = [value.strip() for value in os.environ.get("CHAT_ALLOWED_HOSTS", "").split(",") if value.strip()]
    if allowed_hosts:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=allowed_hosts, www_redirect=False)

    def render_page(name: str, request=None) -> HTMLResponse:
        html = (STATIC_DIR / name).read_text(encoding="utf-8")
        replacements = {"__ASSET_VERSION__": asset_version, "__BASE_PATH__": base_path,
                        "__SITE_ORIGIN__": escape(site_origin, quote=True),
                        "__CHAT_URL__": escape(site_origin + base_path + "/", quote=True)}
        for placeholder, value in replacements.items():
            html = html.replace(placeholder, value)
        desktop = request is not None and (request.query_params.get('desktop') == '1' or request.cookies.get('surf_chat_desktop') == '1')
        if desktop and name == 'index.html':
            from bs4 import BeautifulSoup
            document = BeautifulSoup(html, 'html.parser')
            document.title.string = 'Surf Chat'
            for element in document.select('body > nav.nav, footer.footer, .member-home-link'):
                element.decompose()
            document.body['class'].append('desktop-chat')
            for tag, attributes in [('link', {'rel':'stylesheet', 'href':base_path + '/static/desktop.css'}),
                                    ('script', {'src':base_path + '/static/desktop.js', 'defer':''}),
                                    ('link', {'rel':'manifest', 'href':base_path + '/manifest.webmanifest'})]:
                document.head.append(document.new_tag(tag, attrs=attributes))
            html = str(document)
        native_shell = website_app is not None and request is not None and not desktop
        if native_shell:
            from jinja2 import TemplateNotFound
            try:
                website_app.jinja_env.get_template('base.html')
            except TemplateNotFound:
                native_shell = False
        if native_shell:
            from flask import g
            from markupsafe import Markup
            with membership.context(request):
                try:
                    g.user = membership.read(request)['member']
                except HTTPException:
                    g.user = None
                context = {}
                website_app.update_template_context(context)
                body = re.search(r'<body[^>]*>([\s\S]*)</body>', html).group(1)
                body = re.sub(r'<nav class="nav"[\s\S]*?</nav>', '', body, count=1)
                body = re.sub(r'<footer class="footer"[\s\S]*?</footer>', '', body)
                context.update(active_nav='/team',
                               chat_title='Team Chat' if name == 'index.html' else 'Chat profile' if name == 'profile.html' else 'Chat administration',
                               chat_main=name == 'index.html', chat_base=base_path, chat_origin=site_origin,
                               chat_version=asset_version, chat_content=Markup(body),
                               chat_inline_styles=Markup(''.join(re.findall(r'<style>[\s\S]*?</style>', html))))
                response = HTMLResponse(website_app.jinja_env.get_template('chat_page.html').render(context))
                membership._save(website_app, response)
                response.headers['Cache-Control'] = 'private, no-store'
                return response
        return HTMLResponse(html)

    def get_db():
        db = connect()
        try:
            yield db
        finally:
            db.close()

    def profile_for_member(db, member):
        row = db.execute("SELECT * FROM users WHERE site_member_id = ?", (member["id"],)).fetchone()
        if row is None:
            label = 'Team member'
            with db:
                db.execute("INSERT OR IGNORE INTO users (user_id, username, password_hash, created_at, site_member_id, site_session_version) VALUES (?, ?, '', ?, ?, ?)",
                           ("surf_" + secrets.token_hex(8), label, now(), member["id"], str(member["session_version"])))
                if db.execute("SELECT changes()").fetchone()[0]:
                    db.execute("INSERT INTO account_events(kind, created_at) VALUES ('created', ?)", (now(),))
            row = db.execute("SELECT * FROM users WHERE site_member_id = ?", (member["id"],)).fetchone()
            if row is None:
                raise HTTPException(503, "Could not open your chat profile. Please try again.")
        if not row['profile_complete'] and row['username'] not in ('Team member', (member.get('email') or '').split('@', 1)[0].replace('.', ' ').replace('_', ' ').strip()[:40]):
            db.execute('UPDATE users SET profile_complete=1 WHERE id=?', (row['id'],))
            db.commit()
            row = db.execute('SELECT * FROM users WHERE id=?', (row['id'],)).fetchone()
        return row

    def current_user(request: Request, response: Response, db: sqlite3.Connection = Depends(get_db)) -> sqlite3.Row:
        identity = membership.read(request, response)
        request.state.surf_identity = identity
        user = profile_for_member(db, identity["member"])
        team.sync_team(db, user)
        return user

    def socket_user_allowed(user_id: int, websocket: WebSocket) -> bool:
        try:
            identity = membership.read(websocket)
        except HTTPException:
            return False
        with closing(connect()) as db:
            row = db.execute("SELECT site_member_id FROM users WHERE id = ?", (user_id,)).fetchone()
        return bool(row and row["site_member_id"] == identity["member"]["id"])

    sockets.authorize = socket_user_allowed

    def is_moderator(user: sqlite3.Row) -> bool:
        configured = os.environ.get("CHAT_MODERATOR_USER_IDS", "").split(",")
        configured.append(os.environ.get("CHAT_ADMIN_USER_ID", ""))
        member_ids = {value.strip() for value in os.environ.get("CHAT_MODERATOR_MEMBER_IDS", "").split(",") if value.strip()}
        return (user["site_member_id"] in member_ids or
                user["user_id"].lower() in {value.strip().lower() for value in configured if value.strip()})

    def own_user(user: sqlite3.Row) -> dict:
        return dict(public_user(user), is_moderator=is_moderator(user))


    def current_admin(request: Request, response: Response) -> bool:
        request.state.surf_identity = membership.read(request, response, admin=True)
        return True


    def classify_file(file_name: str | None, file_type: str | None) -> str:
        mime = (file_type or "").lower()
        extension = Path(file_name or "").suffix.lower()
        if mime.startswith("image/") or extension in {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".heic", ".heif"}:
            return "photos"
        if mime.startswith("video/") or extension in {".mp4", ".mov", ".webm", ".mkv", ".avi", ".m4v"}:
            return "videos"
        if mime.startswith("audio/") or extension in {".mp3", ".wav", ".ogg", ".m4a", ".flac", ".aac"}:
            return "audio"
        if mime.startswith("text/") or extension in {".txt", ".md", ".csv", ".json", ".xml", ".html", ".htm", ".log", ".yaml", ".yml"}:
            return "text"
        return "other"

    def member_row(db: sqlite3.Connection, conversation_id: int, user_id: int) -> sqlite3.Row:
        row = db.execute("SELECT * FROM members WHERE conversation_id = ? AND user_id = ?", (conversation_id, user_id)).fetchone()
        if not row:
            raise HTTPException(404, "Conversation not found.")
        return row

    def can_manage(db: sqlite3.Connection, conversation_id: int, user: sqlite3.Row) -> bool:
        member = member_row(db, conversation_id, user["id"])
        return member["role"] in ("owner", "admin") or is_moderator(user)

    def managed_group(db: sqlite3.Connection, conversation_id: int, user: sqlite3.Row) -> sqlite3.Row:
        if not can_manage(db, conversation_id, user):
            raise HTTPException(403, "Only group owners, admins, and team moderators can manage this group.")
        group = db.execute("SELECT * FROM conversations WHERE id = ? AND kind = 'group'", (conversation_id,)).fetchone()
        if not group:
            raise HTTPException(400, "This action is only available in groups.")
        return group

    async def refresh_group(db: sqlite3.Connection, conversation_id: int, extra: list[int] | None = None) -> None:
        ids = [row[0] for row in db.execute("SELECT user_id FROM members WHERE conversation_id = ?", (conversation_id,))]
        await sockets.send_to(ids + (extra or []), {"type": "refresh"})

    def require_posting(db: sqlite3.Connection, conversation_id: int, user: sqlite3.Row) -> None:
        if not user['profile_complete']:
            raise HTTPException(400, 'Choose your display name in Settings before posting.')
        group = db.execute("SELECT kind, announcement_only FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        if group and group["kind"] == "group" and group["announcement_only"] and not can_manage(db, conversation_id, user):
            raise HTTPException(403, "Only owners, admins, and team moderators can post announcements.")

    def serialize_message(db: sqlite3.Connection, message_id: int) -> dict:
        row = db.execute("""
            SELECT m.*, u.user_id AS sender_user_id, u.username AS sender_username,
                   u.avatar_path AS sender_avatar_path
            FROM messages m JOIN users u ON u.id = m.sender_id WHERE m.id = ?
        """, (message_id,)).fetchone()
        reply = None
        if row["reply_to_id"] is not None:
            parent = db.execute("SELECT m.id, m.body, u.username FROM messages m JOIN users u ON u.id = m.sender_id WHERE m.id = ?", (row["reply_to_id"],)).fetchone()
            if parent:
                reply = {"id": parent["id"], "body": parent["body"], "sender_username": parent["username"]}
        reactions = [dict(item) for item in db.execute("SELECT emoji, COUNT(*) AS count FROM message_reactions WHERE message_id = ? GROUP BY emoji", (message_id,)).fetchall()]
        return {
            "id": row["id"], "conversation_id": row["conversation_id"], "sender_id": row["sender_id"],
            "sender_user_id": row["sender_user_id"], "sender_username": row["sender_username"],
            "sender_has_avatar": bool(row["sender_avatar_path"]),
            "body": row["body"], "rich_body": row['rich_body'], "thread_root_id": row['thread_root_id'],
            "reply_count": db.execute('SELECT COUNT(*) FROM messages WHERE thread_root_id=?', (message_id,)).fetchone()[0],
            "last_reply_at": db.execute('SELECT MAX(created_at) FROM messages WHERE thread_root_id=?', (message_id,)).fetchone()[0],
            "edited_at": row['edited_at'],
            "created_at": row["created_at"], "reply_to": reply, "reactions": reactions, "pinned": bool(row["pinned"]),
            "attachment": ({
                "name": row["file_name"], "size": row["file_size"], "type": row["file_type"],
                "url": app_url(f"/api/attachments/{row['id']}"),
                "preview_kind": ('image' if (row['file_type'] or '').startswith('image/') else preview_kind(row['file_name'], b'%PDF-' if row['file_type']=='application/pdf' else b'')[0]),
                "preview_url": app_url(f"/api/attachments/{row['id']}?preview=true"),
                "text_preview_url": app_url(f"/api/attachments/{row['id']}/preview"),
                "expires_at": row['file_expires_at'] if not row['file_path'] else None,
                "expired": bool(not row['file_path'] and row['file_expires_at'] and row['file_expires_at'] <= now())
            } if row["file_name"] else None)
        }

    def serialize_conversation(db: sqlite3.Connection, conversation_id: int, user_id: int) -> dict:
        row = db.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Conversation not found.")
        members = [dict(public_user(m), role=m["role"], available=bool(sockets.connections.get(m["id"]))) for m in db.execute("""
            SELECT u.*, mb.role FROM members mb JOIN users u ON u.id = mb.user_id
            WHERE mb.conversation_id = ? ORDER BY mb.joined_at, u.id
        """, (conversation_id,)).fetchall()]
        own = db.execute("SELECT role, last_read_message_id FROM members WHERE conversation_id = ? AND user_id = ?", (conversation_id, user_id)).fetchone()
        last = db.execute("""
            SELECT body, file_name, sender_id, created_at FROM messages
            WHERE conversation_id = ? ORDER BY id DESC LIMIT 1
        """, (conversation_id,)).fetchone()
        unread = db.execute("""
            SELECT COUNT(*) FROM messages WHERE conversation_id = ? AND id > ? AND sender_id != ?
        """, (conversation_id, own["last_read_message_id"] if own else 0, user_id)).fetchone()[0]
        return {
            "id": row["id"], "kind": row["kind"], "name": row["name"],
            "is_public": bool(row["is_public"]), "created_at": row["created_at"],
            "last_message_at": row["last_message_at"], "members": members,
            "has_avatar": bool(row["avatar_path"]),
            "description": row["description"], "announcement_only": bool(row["announcement_only"]),
            "is_dm": bool(row['is_dm']) or row['kind']=='direct', "channel_slug": row['channel_slug'], "system_key": row['system_key'],
            "can_invite": row['kind']=='group', "can_remove_members": row['kind']=='group' and not row['is_public'],
            "role": own["role"] if own else None, "unread": unread,
            "last_message": ({"body": last["body"], "file_name": last["file_name"],
                              "sender_id": last["sender_id"], "created_at": last["created_at"]} if last else None)
        }


    async def store_avatar(file: UploadFile) -> tuple[str, str]:
        if not file.filename:
            await file.close()
            raise HTTPException(400, "Choose an image to upload.")
        stored_name = uuid.uuid4().hex
        destination = uploads / stored_name
        size = 0
        header = b""
        try:
            with destination.open("wb") as output:
                while chunk := await file.read(256 * 1024):
                    size += len(chunk)
                    if size > 5 * 1024 * 1024:
                        raise HTTPException(413, "Profile pictures must be 5 MB or smaller.")
                    if len(header) < 16:
                        header += chunk[:16 - len(header)]
                    output.write(chunk)
        except Exception:
            destination.unlink(missing_ok=True)
            raise
        finally:
            await file.close()
        mime = image_type(header)
        if not size or not mime:
            destination.unlink(missing_ok=True)
            raise HTTPException(400, "Upload a PNG, JPEG, GIF, or WebP image.")
        return stored_name, mime

    def related_member_ids(db: sqlite3.Connection, user_id: int) -> list[int]:
        return [row[0] for row in db.execute("""
            SELECT DISTINCT other.user_id FROM members mine
            JOIN members other ON other.conversation_id = mine.conversation_id
            WHERE mine.user_id = ? AND other.user_id != ?
        """, (user_id, user_id)).fetchall()]

    team = TeamFeatures(connect=connect, membership=membership, profile_for_member=profile_for_member,
                        member_row=member_row, can_manage=can_manage, require_posting=require_posting,
                        refresh_group=refresh_group,
                        serialize_message=serialize_message, serialize_conversation=serialize_conversation,
                        sockets=sockets, uploads=uploads, max_file_bytes=max_file_bytes, image_type=image_type)
    app.state.dispatch_due = team.dispatch_due

    @app.middleware("http")
    async def same_origin(request: Request, call_next):
        path = request.url.path.removeprefix(base_path) if base_path else request.url.path
        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            if origin and urlparse(origin).netloc.lower() != request.headers.get("host", "").lower():
                return JSONResponse({"detail": "Invalid request origin."}, status_code=403)
        if request.method == 'POST' and re.fullmatch(r'/api/conversations/\d+/messages', path):
            # Check membership and declared size before parsing a large multipart body.
            try:
                membership.read(request)
            except HTTPException as exc:
                return JSONResponse({'detail':exc.detail}, status_code=exc.status_code, headers={'Cache-Control':'no-store'})
            content_length = request.headers.get('content-length', '')
            if content_length.isdigit() and int(content_length) > max_file_bytes + 2 * 1024 * 1024:
                return JSONResponse({'detail':f'Files must be {max_file_mb:,} MB or smaller.'}, status_code=413, headers={'Cache-Control':'no-store'})
        response = await call_next(request)
        if path == '/' and request.query_params.get('desktop') == '1':
            response.set_cookie('surf_chat_desktop', '1', max_age=31536000, path='/', httponly=True,
                                secure=request.url.scheme == 'https', samesite='lax')
        if path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        elif path == "/" or path.startswith(("/static/", "/profile/")):
            if 'no-store' not in response.headers.get('Cache-Control', ''):
                response.headers["Cache-Control"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN" if path.startswith('/api/attachments/') and request.query_params.get('preview') == 'true' else "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        return response

    @app.get("/")
    def index(request: Request):
        return render_page("index.html", request)

    @app.get('/manifest.webmanifest')
    def desktop_manifest():
        return JSONResponse({'id': base_path + '/?desktop=1', 'name':'Surf Chat', 'short_name':'Surf Chat',
                             'start_url':base_path + '/?desktop=1', 'scope':base_path + '/',
                             'display':'standalone', 'background_color':'#0d1f28', 'theme_color':'#0d1f28',
                             'icons':[{'src':base_path + '/static/brand/surf-logo.png', 'sizes':'any', 'type':'image/png'}]},
                            media_type='application/manifest+json')

    @app.get("/healthz")
    def health():
        membership.health()
        with closing(connect()) as db:
            db.execute("SELECT 1 FROM users LIMIT 1").fetchone()
        return {"status": "ok"}

    @app.get("/admin-data-viewer")
    def admin_page(request: Request):
        response = render_page("admin.html", request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Robots-Tag"] = "noindex, nofollow, noarchive"
        return response

    @app.get("/login")
    def website_login(request: Request):
        response = RedirectResponse(site_origin + "/team", status_code=303)
        secure = os.environ.get("SURF_COOKIE_SECURE") == "1" or request.url.scheme == "https"
        response.set_cookie("surf_chat_return", "1", max_age=600, path="/", httponly=True, secure=secure, samesite="lax")
        return response


    @app.post("/api/auth/logout")
    async def logout(request: Request, response: Response, user: sqlite3.Row = Depends(current_user)):
        await asyncio.to_thread(membership.logout, request, response)
        return {"ok": True}

    @app.post("/api/admin/logout")
    def admin_logout(request: Request, response: Response, _: bool = Depends(current_admin)):
        membership.logout(request, response)
        return {"ok": True}


    @app.get("/api/admin/metrics")
    def admin_metrics(request: Request, _: bool = Depends(current_admin), db: sqlite3.Connection = Depends(get_db)):
        events = {row["kind"]: row["count"] for row in db.execute(
            "SELECT kind, COUNT(*) AS count FROM account_events GROUP BY kind").fetchall()}
        categories = {name: {"files": 0, "bytes": 0} for name in ("text", "photos", "videos", "audio", "other")}
        for row in db.execute("SELECT file_name, file_type, file_size FROM messages WHERE file_path IS NOT NULL"):
            category = categories[classify_file(row["file_name"], row["file_type"])]
            category["files"] += 1
            category["bytes"] += row["file_size"] or 0
        avatar_rows = db.execute("""
            SELECT avatar_path FROM users WHERE avatar_path IS NOT NULL
            UNION ALL
            SELECT avatar_path FROM conversations WHERE avatar_path IS NOT NULL
        """).fetchall()
        for row in avatar_rows:
            path = uploads / row["avatar_path"]
            categories["photos"]["files"] += 1
            if path.is_file():
                categories["photos"]["bytes"] += path.stat().st_size
        database_bytes = 0
        for path in (db_path, Path(str(db_path) + "-wal"), Path(str(db_path) + "-shm")):
            if path.is_file():
                database_bytes += path.stat().st_size
        return {
            "csrf_token": request.state.surf_identity["csrf_token"],
            "accounts": {
                "created": events.get("created", 0),
                "active": db.execute("SELECT COUNT(*) FROM users").fetchone()[0],
                "deleted": events.get("deleted", 0),
            },
            "storage": categories,
            "database_bytes": database_bytes,
        }


    @app.get("/api/me")
    def me(request: Request, user: sqlite3.Row = Depends(current_user)):
        return {"user": own_user(user), "csrf_token": request.state.surf_identity["csrf_token"], 'upload_policy':upload_policy}

    @app.patch("/api/me/profile")
    async def update_profile(payload: ProfileInput, user: sqlite3.Row = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
        name, ident = payload.username.strip(), payload.user_id.strip()
        if not 2 <= len(name) <= 40 or not USER_ID_RE.fullmatch(ident):
            raise HTTPException(400, "Use a 2–40 character display name and a 3–24 character ID with letters, numbers, or underscores.")
        reserved = os.environ.get("CHAT_MODERATOR_USER_IDS", "").split(",") + [os.environ.get("CHAT_ADMIN_USER_ID", "")]
        if ident.lower() != user["user_id"].lower() and ident.lower() in {value.strip().lower() for value in reserved if value.strip()}:
            raise HTTPException(403, "That user ID is reserved for a team moderator.")
        try:
            with db:
                db.execute("UPDATE users SET username = ?, user_id = ?, profile_complete=1 WHERE id = ?", (name, ident, user["id"]))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "That user ID is already in use.")
        await sockets.send_to(related_member_ids(db, user["id"]), {"type": "refresh"})
        return {"user": own_user(db.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone())}

    @app.post("/api/me/avatar")
    async def update_my_avatar(file: UploadFile = File(...), user: sqlite3.Row = Depends(current_user),
                               db: sqlite3.Connection = Depends(get_db)):
        stored_name, mime = await store_avatar(file)
        old_path = user["avatar_path"]
        db.execute("UPDATE users SET avatar_path = ?, avatar_type = ? WHERE id = ?", (stored_name, mime, user["id"]))
        db.commit()
        if old_path:
            (uploads / old_path).unlink(missing_ok=True)
        await sockets.send_to(related_member_ids(db, user["id"]), {"type": "avatar", "user_id": user["id"], "has_avatar": True})
        return {"ok": True}

    @app.get("/api/avatars/users/{user_id}")
    def user_avatar(user_id: int, user: sqlite3.Row = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
        row = db.execute("SELECT avatar_path, avatar_type FROM users WHERE id = ?", (user_id,)).fetchone()
        if not row or not row["avatar_path"]:
            raise HTTPException(404, "Profile picture not found.")
        path = uploads / row["avatar_path"]
        if not path.is_file():
            raise HTTPException(404, "Profile picture is missing.")
        response = FileResponse(path, media_type=row["avatar_type"])
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.post("/api/conversations/{conversation_id}/avatar")
    async def update_conversation_avatar(conversation_id: int, file: UploadFile = File(...),
                                         user: sqlite3.Row = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
        member_row(db, conversation_id, user["id"])
        conversation = db.execute("SELECT kind FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        if conversation["kind"] == "group":
            managed_group(db, conversation_id, user)
        stored_name, mime = await store_avatar(file)
        current = db.execute("SELECT avatar_path FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        old_path = current["avatar_path"]
        db.execute("UPDATE conversations SET avatar_path = ?, avatar_type = ? WHERE id = ?", (stored_name, mime, conversation_id))
        db.commit()
        if old_path:
            (uploads / old_path).unlink(missing_ok=True)
        member_ids = [row[0] for row in db.execute("SELECT user_id FROM members WHERE conversation_id = ?", (conversation_id,)).fetchall()]
        await sockets.send_to(member_ids, {"type": "refresh"})
        return {"ok": True}

    @app.get("/api/avatars/conversations/{conversation_id}")
    def conversation_avatar(conversation_id: int, user: sqlite3.Row = Depends(current_user),
                            db: sqlite3.Connection = Depends(get_db)):
        member_row(db, conversation_id, user["id"])
        row = db.execute("SELECT avatar_path, avatar_type FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        if not row or not row["avatar_path"]:
            raise HTTPException(404, "Conversation picture not found.")
        path = uploads / row["avatar_path"]
        if not path.is_file():
            raise HTTPException(404, "Conversation picture is missing.")
        response = FileResponse(path, media_type=row["avatar_type"])
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.get("/profile/{user_id}")
    def profile_page(user_id: str, request: Request):
        return render_page("profile.html", request)

    @app.get("/api/public/users/{user_id}")
    def public_profile(user_id: str, db: sqlite3.Connection = Depends(get_db)):
        row = db.execute("SELECT user_id, username FROM users WHERE user_id = ? COLLATE NOCASE AND allow_anonymous_name = 1", (user_id,)).fetchone()
        if not row:
            raise HTTPException(404, "This profile is not available publicly.")
        return {"user_id": row["user_id"], "username": row["username"]}

    @app.get("/api/settings")
    def get_settings(user: sqlite3.Row = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
        return {"allow_anonymous_name": bool(user["allow_anonymous_name"]), "theme": user["theme"],
                "accent_color": user["accent_color"], "enter_to_send": bool(user['enter_to_send'])}

    @app.put("/api/settings")
    def update_settings(payload: SettingsInput, user: sqlite3.Row = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
        if payload.theme not in {"light", "dark", "system"}:
            raise HTTPException(400, "Choose light, dark, or system appearance.")
        if payload.accent_color not in {"purple", "blue", "green", "coral"}:
            raise HTTPException(400, "Choose one of the available theme colors.")
        db.execute("UPDATE users SET allow_anonymous_name = ?, theme = ?, accent_color = ?, enter_to_send = COALESCE(?, enter_to_send) WHERE id = ?",
                   (int(payload.allow_anonymous_name), payload.theme, payload.accent_color,
                    int(payload.enter_to_send) if payload.enter_to_send is not None else None, user["id"]))
        db.commit()
        return {"ok": True}



    @app.get("/api/users")
    def search_users(query: str = Query("", max_length=80), user: sqlite3.Row = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
        q = query.strip()
        escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        rows = db.execute("""
            SELECT * FROM users WHERE id != ? AND username LIKE ? ESCAPE '\\'
            ORDER BY username COLLATE NOCASE, id LIMIT 100
        """, (user["id"], f"%{escaped}%")).fetchall()
        active_ids = {member['id'] for member in membership.enabled_members()}
        return {"users": [public_user(row) for row in rows if row['site_member_id'] in active_ids]}

    @app.get("/api/conversations")
    def conversations(user: sqlite3.Row = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
        ids = db.execute("""
            SELECT c.id FROM conversations c JOIN members m ON m.conversation_id = c.id
            WHERE m.user_id = ? ORDER BY c.last_message_at DESC, c.id DESC
        """, (user["id"],)).fetchall()
        return {"conversations": [serialize_conversation(db, row["id"], user["id"]) for row in ids]}


    @app.patch("/api/groups/{conversation_id}/members/{target_id}")
    async def change_member_role(conversation_id: int, target_id: int, payload: MemberRoleInput,
                                 user: sqlite3.Row = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
        managed_group(db, conversation_id, user)
        own = member_row(db, conversation_id, user["id"])
        target = member_row(db, conversation_id, target_id)
        if payload.role not in ("owner", "admin", "member"):
            raise HTTPException(400, "Choose owner, admin, or member.")
        if own["role"] != "owner" and not is_moderator(user):
            raise HTTPException(403, "Only the group owner or a team moderator can change roles.")
        if target["role"] == "owner":
            raise HTTPException(400, "Transfer ownership to another member before changing the owner's role.")
        with db:
            if payload.role == "owner":
                db.execute("UPDATE members SET role = 'admin' WHERE conversation_id = ? AND role = 'owner'", (conversation_id,))
                db.execute("UPDATE conversations SET created_by = ? WHERE id = ?", (target_id, conversation_id))
            db.execute("UPDATE members SET role = ? WHERE conversation_id = ? AND user_id = ?", (payload.role, conversation_id, target_id))
        await refresh_group(db, conversation_id)
        return {"conversation": serialize_conversation(db, conversation_id, user["id"])}


    @app.get("/api/conversations/{conversation_id}/pins")
    def pinned_messages(conversation_id: int, user: sqlite3.Row = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
        member_row(db, conversation_id, user["id"])
        rows = db.execute("SELECT id FROM messages WHERE conversation_id = ? AND pinned = 1 ORDER BY id DESC", (conversation_id,)).fetchall()
        return {"messages": [serialize_message(db, row["id"]) for row in rows]}

    @app.patch("/api/conversations/{conversation_id}/messages/{message_id}/pin")
    async def pin_message(conversation_id: int, message_id: int, payload: PinInput,
                          user: sqlite3.Row = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
        member_row(db, conversation_id, user["id"])
        group = db.execute("SELECT kind FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        row = db.execute("SELECT pinned FROM messages WHERE id = ? AND conversation_id = ?", (message_id, conversation_id)).fetchone()
        if not row:
            raise HTTPException(404, "Message not found.")
        if payload.pinned and not row["pinned"] and db.execute("SELECT COUNT(*) FROM messages WHERE conversation_id = ? AND pinned = 1", (conversation_id,)).fetchone()[0] >= 20:
            raise HTTPException(400, "Unpin a message first. Conversations can have up to 20 pinned messages.")
        db.execute("UPDATE messages SET pinned = ? WHERE id = ?", (int(payload.pinned), message_id))
        db.commit()
        message = serialize_message(db, message_id)
        ids = [row[0] for row in db.execute("SELECT user_id FROM members WHERE conversation_id = ?", (conversation_id,))]
        await sockets.send_to(ids, {"type": "message_update", "message": message})
        return {"message": message}


    @app.post("/api/conversations/{conversation_id}/read")
    def mark_read(conversation_id: int, user: sqlite3.Row = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
        member_row(db, conversation_id, user["id"])
        last_id = db.execute("SELECT COALESCE(MAX(id), 0) FROM messages WHERE conversation_id = ?", (conversation_id,)).fetchone()[0]
        db.execute("UPDATE members SET last_read_message_id = MAX(last_read_message_id, ?) WHERE conversation_id = ? AND user_id = ?",
                   (last_id, conversation_id, user["id"]))
        db.commit()
        return {"ok": True}


    @app.post("/api/conversations/{conversation_id}/messages/{message_id}/reactions")
    async def toggle_reaction(conversation_id: int, message_id: int, payload: dict,
                              user: sqlite3.Row = Depends(current_user), db: sqlite3.Connection = Depends(get_db)):
        member_row(db, conversation_id, user["id"])
        emoji = payload.get("emoji")
        if not isinstance(emoji, str) or (emoji not in CUSTOM_EMOJI_CODES and (
                len(emoji) > 8 or not emoji.strip() or ":" in emoji)):
            raise HTTPException(400, "Choose a valid emoji.")
        if not db.execute("SELECT 1 FROM messages WHERE id = ? AND conversation_id = ?", (message_id, conversation_id)).fetchone():
            raise HTTPException(404, "Message not found.")
        existing = db.execute("SELECT 1 FROM message_reactions WHERE message_id = ? AND user_id = ? AND emoji = ?", (message_id, user["id"], emoji)).fetchone()
        if existing:
            db.execute("DELETE FROM message_reactions WHERE message_id = ? AND user_id = ? AND emoji = ?", (message_id, user["id"], emoji))
        else:
            db.execute("INSERT INTO message_reactions(message_id, user_id, emoji) VALUES (?, ?, ?)", (message_id, user["id"], emoji))
        db.commit()
        message = serialize_message(db, message_id)
        member_ids = [r[0] for r in db.execute("SELECT user_id FROM members WHERE conversation_id = ?", (conversation_id,)).fetchall()]
        await sockets.send_to(member_ids, {"type": "message_update", "message": message})
        return {"message": message}


    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket):
        origin = websocket.headers.get("origin")
        if origin and urlparse(origin).netloc.lower() != websocket.headers.get("host", "").lower():
            await websocket.close(code=1008)
            return
        try:
            identity = await asyncio.to_thread(membership.read, websocket)
            with closing(connect()) as db:
                row = profile_for_member(db, identity["member"])
                user_id, username = row["id"], row["username"]
        except HTTPException:
            await websocket.close(code=1008)
            return
        was_online = bool(sockets.connections.get(user_id))
        await websocket.accept()
        sockets.connections[user_id].add(websocket)
        with closing(connect()) as db:
            peer_rows = db.execute("""
                SELECT DISTINCT u.id, u.user_id, u.username FROM members mine
                JOIN members other ON other.conversation_id = mine.conversation_id
                JOIN users u ON u.id = other.user_id
                WHERE mine.user_id = ? AND other.user_id != ?
            """, (user_id, user_id)).fetchall()
            peer_ids = [peer["id"] for peer in peer_rows]
            online_peers = [peer for peer in peer_rows if sockets.connections.get(peer["id"])]
        for peer in online_peers:
            try:
                await websocket.send_json({"type": "presence", "user_id": peer["id"], "available": True})
            except Exception:
                break
        if not was_online:
            await sockets.send_to(peer_ids, {"type": "presence", "user_id": user_id, "available": True})
        try:
            while True:
                try:
                    message = await asyncio.wait_for(websocket.receive_text(), timeout=30)
                except asyncio.TimeoutError:
                    message = None
                if not await asyncio.to_thread(socket_user_allowed, user_id, websocket):
                    await websocket.close(code=1008)
                    break
                if message is None:
                    continue
                if message == "ping":
                    await websocket.send_text("pong")
                    continue
                try:
                    payload = json.loads(message)
                    conversation_id = int(payload.get("conversation_id"))
                except (json.JSONDecodeError, TypeError, ValueError, AttributeError):
                    continue
                event_type = payload.get("type")
                if event_type != "typing":
                    if event_type not in {"call_invite", "call_join", "call_decline", "call_leave", "call_signal"}:
                        continue
                    target_id = payload.get("target_id")
                    if target_id is not None:
                        try:
                            target_id = int(target_id)
                        except (TypeError, ValueError):
                            continue
                    call_id = str(payload.get("call_id", ""))
                    if not call_id or len(call_id) > 80 or (event_type == "call_signal" and target_id is None):
                        continue
                    with closing(connect()) as db:
                        if not db.execute("SELECT 1 FROM members WHERE conversation_id = ? AND user_id = ?",
                                          (conversation_id, user_id)).fetchone():
                            continue
                        peer_ids = [peer[0] for peer in db.execute(
                            "SELECT user_id FROM members WHERE conversation_id = ? AND user_id != ?",
                            (conversation_id, user_id)).fetchall()]
                        if target_id is not None and target_id not in peer_ids:
                            continue
                        recipients = [target_id] if target_id is not None else peer_ids
                    safe = {"type": event_type, "conversation_id": conversation_id,
                            "call_id": call_id,
                            "from_id": user_id, "from_name": username}
                    if event_type == "call_signal":
                        signal = payload.get("signal")
                        if not isinstance(signal, dict) or len(json.dumps(signal)) > 16000:
                            continue
                        safe["signal"] = signal
                    await sockets.send_to(recipients, safe)
                    continue
                is_typing = bool(payload.get("is_typing"))
                with closing(connect()) as db:
                    if not db.execute("SELECT 1 FROM members WHERE conversation_id = ? AND user_id = ?",
                                      (conversation_id, user_id)).fetchone():
                        continue
                    peer_ids = [peer[0] for peer in db.execute(
                        "SELECT user_id FROM members WHERE conversation_id = ? AND user_id != ?",
                        (conversation_id, user_id)).fetchall()]
                key = (conversation_id, user_id)
                if is_typing:
                    sockets.typing[key] = (username, now())
                else:
                    sockets.typing.pop(key, None)
                await sockets.send_to(peer_ids, {"type": "typing", "conversation_id": conversation_id,
                                                 "user_id": user_id, "username": username,
                                                 "is_typing": is_typing})
        except WebSocketDisconnect:
            pass
        finally:
            sockets.connections[user_id].discard(websocket)
            if not sockets.connections[user_id]:
                sockets.connections.pop(user_id, None)
                with closing(connect()) as db:
                    peer_ids = related_member_ids(db, user_id)
                    typing_rows = [(conversation_id, name) for (conversation_id, typing_user_id), (name, _) in list(sockets.typing.items())
                                   if typing_user_id == user_id]
                    for conversation_id, _ in typing_rows:
                        sockets.typing.pop((conversation_id, user_id), None)
                        recipients = [peer[0] for peer in db.execute(
                            "SELECT user_id FROM members WHERE conversation_id = ? AND user_id != ?",
                            (conversation_id, user_id)).fetchall()]
                        await sockets.send_to(recipients, {"type": "typing", "conversation_id": conversation_id,
                                                          "user_id": user_id, "username": username,
                                                          "is_typing": False})
                await sockets.send_to(peer_ids, {"type": "presence", "user_id": user_id, "available": False})

    team.install(app, current_user, get_db)
    if base_path:
        mounted = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
        mounted.mount(base_path, app)
        mounted.state.db_path = db_path
        mounted.state.uploads_path = uploads
        mounted.state.membership = membership
        mounted.state.base_path = base_path
        mounted.state.dispatch_due = team.dispatch_due
        return mounted
    return app
