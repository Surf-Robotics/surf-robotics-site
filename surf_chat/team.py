"""Team channels, threaded messages, attachment previews, and durable scheduling."""
from __future__ import annotations

import asyncio
import logging
import re
import sqlite3
import time
import uuid
from contextlib import closing

from fastapi import Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .formatting import message_content, preview_kind

log = logging.getLogger(__name__)


class DirectMembers(BaseModel):
    user_id: str = ''
    user_ids: list[str] = Field(default_factory=list)
    name: str = ''


class ChannelInput(BaseModel):
    name: str
    is_public: bool = False
    invite_ids: list[str] = Field(default_factory=list)
    description: str = ''
    announcement_only: bool = False


class RescheduleInput(BaseModel):
    scheduled_at: int = Field(gt=0, le=4102444800)


class TeamFeatures:
    def __init__(self, **services):
        self.__dict__.update(services)
        with closing(self.connect()) as db:
            for table, columns in {
                'users': [('profile_complete', 'INTEGER NOT NULL DEFAULT 0')],
                'conversations': [('is_dm', 'INTEGER NOT NULL DEFAULT 0'), ('channel_slug', 'TEXT'), ('system_key', 'TEXT')],
                'messages': [('rich_body', "TEXT NOT NULL DEFAULT ''"), ('thread_root_id', 'INTEGER REFERENCES messages(id) ON DELETE CASCADE'), ('edited_at', 'INTEGER'), ('file_expires_at', 'INTEGER')],
            }.items():
                known = {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}
                for name, definition in columns:
                    if name not in known:
                        db.execute(f'ALTER TABLE {table} ADD COLUMN {name} {definition}')
            db.executescript('''
                CREATE UNIQUE INDEX IF NOT EXISTS idx_channel_slug ON conversations(channel_slug) WHERE channel_slug IS NOT NULL;
                CREATE UNIQUE INDEX IF NOT EXISTS idx_channel_system_key ON conversations(system_key) WHERE system_key IS NOT NULL;
                CREATE INDEX IF NOT EXISTS idx_thread_messages ON messages(conversation_id,thread_root_id,id);
                CREATE TABLE IF NOT EXISTS scheduled_messages (
                    id INTEGER PRIMARY KEY, conversation_id INTEGER NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                    sender_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    member_version TEXT NOT NULL, body TEXT NOT NULL, rich_body TEXT NOT NULL DEFAULT '',
                    thread_root_id INTEGER REFERENCES messages(id) ON DELETE CASCADE,
                    file_name TEXT, file_path TEXT, file_size INTEGER, file_type TEXT,
                    scheduled_at INTEGER NOT NULL, created_at INTEGER NOT NULL,
                    status TEXT NOT NULL DEFAULT 'queued', error TEXT,
                    message_id INTEGER REFERENCES messages(id) ON DELETE SET NULL
                );
                CREATE INDEX IF NOT EXISTS idx_scheduled_due ON scheduled_messages(status,scheduled_at);
            ''')
            if 'file_expires_at' not in {row['name'] for row in db.execute('PRAGMA table_info(scheduled_messages)')}:
                db.execute('ALTER TABLE scheduled_messages ADD COLUMN file_expires_at INTEGER')
            for table in ('messages', 'scheduled_messages'):
                db.execute(f'UPDATE {table} SET file_expires_at=created_at+? WHERE file_size>? AND file_expires_at IS NULL', (self.retention_seconds, self.temporary_file_bytes))
                db.execute(f'CREATE INDEX IF NOT EXISTS idx_{table}_file_expiry ON {table}(file_expires_at) WHERE file_path IS NOT NULL')
            db.commit()

    def sync_team(self, db, user):
        """Every enabled website member belongs to every team-wide channel."""
        active = self.membership.enabled_members()
        profiles = [self.profile_for_member(db, member) for member in active]
        stamp = int(time.time())
        db.execute('BEGIN IMMEDIATE')
        with db:
            for name, description in (
                ('general', 'Team announcements, questions, and everyday conversation.'),
                ('hardware', 'Robot mechanisms, CAD, fabrication, and electrical systems.'),
                ('software', 'Robot code, autonomous routines, controls, and debugging.'),
                ('outreach', 'Community events, sponsors, and team outreach.'),
            ):
                existing = db.execute('SELECT id FROM conversations WHERE system_key=?', (name,)).fetchone()
                if not existing:
                    # Reuse a matching existing public channel when migrating.
                    existing = db.execute("SELECT id FROM conversations WHERE kind='group' AND is_dm=0 AND is_public=1 AND lower(name)=? LIMIT 1", (name,)).fetchone()
                    if existing:
                        db.execute('UPDATE conversations SET system_key=?,channel_slug=? WHERE id=?', (name, name, existing['id']))
                    else:
                        db.execute("INSERT INTO conversations (kind,name,is_public,created_by,created_at,last_message_at,description,system_key,channel_slug) VALUES ('group',?,1,?,?,?,?,?,?)",
                                   (name, user['id'], stamp, stamp, description, name, name))
                        cid = db.execute('SELECT last_insert_rowid()').fetchone()[0]
                        db.execute("INSERT INTO members VALUES (?,?,'owner',?,0)", (cid, user['id'], stamp))
            public_ids = [row[0] for row in db.execute("SELECT id FROM conversations WHERE kind='group' AND is_dm=0 AND is_public=1")]
            active_ids = {profile['id'] for profile in profiles}
            for cid in public_ids:
                for profile in profiles:
                    db.execute("INSERT OR IGNORE INTO members VALUES (?,?,'member',?,0)", (cid, profile['id'], stamp))
                for row in db.execute('SELECT user_id FROM members WHERE conversation_id=?', (cid,)).fetchall():
                    if row[0] not in active_ids:
                        db.execute('DELETE FROM members WHERE conversation_id=? AND user_id=?', (cid, row[0]))
                db.execute('DELETE FROM group_bans WHERE conversation_id=?', (cid,))

    def active_target(self, db, ident):
        row = db.execute('SELECT * FROM users WHERE user_id=? COLLATE NOCASE', (ident.strip().lstrip('@'),)).fetchone()
        if not row:
            raise HTTPException(404, 'No team member has that chat ID.')
        source = self.membership._find('id', row['site_member_id'])
        if not source or source['disabled']:
            raise HTTPException(404, 'That member is no longer enabled.')
        return row

    @staticmethod
    def slug(name):
        slug = re.sub(r'[^a-z0-9_-]+', '-', name.strip().lower().lstrip('#')).strip('-')
        if not 2 <= len(slug) <= 60:
            raise HTTPException(400, 'Channel names need 2–60 letters, numbers, dashes, or underscores.')
        return slug

    def group(self, db, cid, user, manage=False):
        self.member_row(db, cid, user['id'])
        row = db.execute("SELECT * FROM conversations WHERE id=? AND kind='group'", (cid,)).fetchone()
        if not row:
            raise HTTPException(400, 'This action is for channels and group messages.')
        if manage and not self.can_manage(db, cid, user):
            raise HTTPException(403, 'Only the owner or a channel admin can change these settings.')
        return row

    async def broadcast(self, db, cid, payload):
        ids = [row[0] for row in db.execute('SELECT user_id FROM members WHERE conversation_id=?', (cid,))]
        await self.sockets.send_to(ids, payload)

    def root_for(self, db, cid, root):
        if root is None:
            return None
        row = db.execute('SELECT id,thread_root_id FROM messages WHERE id=? AND conversation_id=?', (root, cid)).fetchone()
        if not row:
            raise HTTPException(404, 'The thread is no longer available.')
        return row['thread_root_id'] or row['id']

    async def store_file(self, file):
        if file is None or not file.filename:
            return dict(file_name=None, file_path=None, file_size=None, file_type=None, file_expires_at=None)
        name = file.filename.replace('\\', '/').rsplit('/', 1)[-1][:160] or 'attachment'
        key = uuid.uuid4().hex
        path = self.uploads / key
        size, header = 0, b''
        try:
            with path.open('wb') as output:
                while chunk := await file.read(1024 * 1024):
                    size += len(chunk)
                    if size > self.max_file_bytes:
                        raise HTTPException(413, f'Files must be {self.max_file_bytes // (1024 * 1024):,} MB or smaller.')
                    if len(header) < 32:
                        header += chunk[:32 - len(header)]
                    output.write(chunk)
            kind, media = preview_kind(name, header)
            media = self.image_type(header) or media
            expires = int(time.time()) + self.retention_seconds if size > self.temporary_file_bytes else None
            return dict(file_name=name, file_path=key, file_size=size, file_type=media, file_expires_at=expires)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        finally:
            await file.close()

    def insert_message(self, db, cid, sender, body, rich, root, attachment, reply=None):
        stamp = int(time.time())
        cursor = db.execute('''INSERT INTO messages
            (conversation_id,sender_id,body,rich_body,thread_root_id,reply_to_id,file_name,file_path,file_size,file_type,created_at,file_expires_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?)''',
            (cid, sender, body, rich, root, reply, attachment['file_name'], attachment['file_path'], attachment['file_size'], attachment['file_type'], stamp, attachment['file_expires_at']))
        db.execute('UPDATE conversations SET last_message_at=? WHERE id=?', (stamp, cid))
        db.execute('UPDATE members SET last_read_message_id=? WHERE conversation_id=? AND user_id=?', (cursor.lastrowid, cid, sender))
        return cursor.lastrowid

    def tree_files(self, db, ids):
        if not ids:
            return set(), []
        keys = ','.join('?' for _ in ids)
        rows = db.execute(f'SELECT id,file_path FROM messages WHERE id IN ({keys}) OR thread_root_id IN ({keys})', ids + ids).fetchall()
        message_ids = [row['id'] for row in rows]
        files = {row['file_path'] for row in rows if row['file_path']}
        if message_ids:
            placeholders = ','.join('?' for _ in message_ids)
            files.update(row[0] for row in db.execute(f'SELECT file_path FROM scheduled_messages WHERE thread_root_id IN ({placeholders}) AND file_path IS NOT NULL AND status != \'sent\'', message_ids))
        return files, message_ids

    def expire_files(self):
        """Remove expired file bytes while retaining the surrounding messages."""
        changed = []
        with closing(self.connect()) as db:
            db.execute('BEGIN IMMEDIATE')
            try:
                stamp = int(time.time())
                # Keep the path until unlink succeeds so a temporary filesystem
                # error is retried on the next pass, including after a restart.
                for table in ('messages', 'scheduled_messages'):
                    rows = db.execute(f'SELECT id,file_path FROM {table} WHERE file_path IS NOT NULL AND file_expires_at<=?', (stamp,)).fetchall()
                    for row in rows:
                        try:
                            (self.uploads / row['file_path']).unlink(missing_ok=True)
                        except OSError:
                            log.warning('Could not remove expired attachment; will retry', exc_info=True)
                            continue
                        db.execute(f'UPDATE {table} SET file_path=NULL WHERE id=?', (row['id'],))
                        if table == 'messages':
                            changed.append(row['id'])
                        else:
                            db.execute("UPDATE scheduled_messages SET status='failed',error='The attachment expired after 14 days. Create a new message to upload it again.' WHERE id=? AND status='queued'", (row['id'],))
                messages = [self.serialize_message(db, ident) for ident in changed]
                db.commit()
                return messages
            except BaseException:
                db.rollback()
                raise

    def deliver_due(self):
        events = []
        with closing(self.connect()) as db:
            candidates = [row[0] for row in db.execute("SELECT id FROM scheduled_messages WHERE status='queued' AND scheduled_at<=? ORDER BY scheduled_at,id LIMIT 50", (int(time.time()),))]
            for ident in candidates:
                job = db.execute('SELECT s.*,u.site_member_id FROM scheduled_messages s JOIN users u ON u.id=s.sender_id WHERE s.id=?', (ident,)).fetchone()
                if not job:
                    continue
                try:
                    member = self.membership._find('id', job['site_member_id'])
                except HTTPException:
                    continue  # A source outage must not discard a queued message.
                error = None
                if job['file_expires_at'] and job['file_expires_at'] <= int(time.time()):
                    error = 'The attachment expired after 14 days. Create a new message to upload it again.'
                if not member or member['disabled'] or str(member['session_version']) != job['member_version']:
                    error = 'Your membership was disabled or revoked before delivery.'
                db.execute('BEGIN IMMEDIATE')
                try:
                    current = db.execute('SELECT status FROM scheduled_messages WHERE id=?', (ident,)).fetchone()
                    if not current or current['status'] != 'queued':
                        db.rollback()
                        continue
                    try:
                        self.member_row(db, job['conversation_id'], job['sender_id'])
                        author = db.execute('SELECT * FROM users WHERE id=?', (job['sender_id'],)).fetchone()
                        self.require_posting(db, job['conversation_id'], author)
                        self.root_for(db, job['conversation_id'], job['thread_root_id'])
                    except HTTPException as exc:
                        error = str(exc.detail)
                    if error:
                        db.execute("UPDATE scheduled_messages SET status='failed',error=? WHERE id=?", (error, ident))
                        db.commit()
                        continue
                    mid = self.insert_message(db, job['conversation_id'], job['sender_id'], job['body'], job['rich_body'], job['thread_root_id'], dict(job))
                    db.execute("UPDATE scheduled_messages SET status='sent',message_id=?,error=NULL WHERE id=?", (mid, ident))
                    db.commit()
                    events.append(self.serialize_message(db, mid))
                except BaseException:
                    db.rollback()
                    raise
        return events

    async def dispatch_due(self):
        expired = await asyncio.to_thread(self.expire_files)
        events = await asyncio.to_thread(self.deliver_due)
        with closing(self.connect()) as db:
            for message in expired:
                await self.broadcast(db, message['conversation_id'], {'type': 'message_update', 'message': message})
            for message in events:
                await self.broadcast(db, message['conversation_id'], {'type': 'message', 'message': message})
                if message['thread_root_id']:
                    await self.broadcast(db, message['conversation_id'], {'type': 'message_update', 'message': self.serialize_message(db, message['thread_root_id'])})
        return len(events)

    async def scheduler(self):
        while True:
            try:
                await self.dispatch_due()
            except Exception:
                log.exception('Could not process scheduled chat messages')
            await asyncio.sleep(1)

    def install(self, app, current_user, get_db):
        f = self

        @app.post('/api/conversations/direct')
        async def direct(payload: DirectMembers, user=Depends(current_user), db=Depends(get_db)):
            requested = list(dict.fromkeys(value.strip().lower().lstrip('@') for value in ([payload.user_id] + payload.user_ids) if value.strip()))
            targets = [f.active_target(db, ident) for ident in requested]
            targets = [target for target in targets if target['id'] != user['id']]
            if not 1 <= len(targets) <= 30:
                raise HTTPException(400, 'Choose 1–30 other team members.')
            ids = sorted([user['id']] + [target['id'] for target in targets])
            key = ':'.join(str(ident) for ident in ids)
            if len(ids) > 2:
                key = 'group:' + key
            db.execute('BEGIN IMMEDIATE')
            existing = db.execute('SELECT id FROM conversations WHERE direct_key=?', (key,)).fetchone()
            if existing:
                db.commit()
                return {'conversation': f.serialize_conversation(db, existing['id'], user['id'])}
            stamp = int(time.time())
            with db:
                cursor = db.execute('INSERT INTO conversations (kind,is_dm,name,direct_key,created_by,created_at,last_message_at) VALUES (?,?,?,?,?,?,?)',
                                    ('direct' if len(ids) == 2 else 'group', 1, payload.name.strip()[:60] or None, key, user['id'], stamp, stamp))
                cid = cursor.lastrowid
                db.executemany('INSERT INTO members VALUES (?,?,?,?,0)', [(cid, ident, 'owner' if ident == user['id'] and len(ids) > 2 else 'member', stamp) for ident in ids])
            await f.refresh_group(db, cid)
            return {'conversation': f.serialize_conversation(db, cid, user['id'])}

        @app.post('/api/groups')
        async def create_channel(payload: ChannelInput, user=Depends(current_user), db=Depends(get_db)):
            slug = f.slug(payload.name)
            if len(payload.description.strip()) > 500 or len(payload.invite_ids) > 100:
                raise HTTPException(400, 'Use a description up to 500 characters and at most 100 invites.')
            targets = {target['id']: target for target in (f.active_target(db, ident) for ident in payload.invite_ids)}
            stamp = int(time.time())
            try:
                with db:
                    cursor = db.execute("INSERT INTO conversations (kind,name,channel_slug,is_public,created_by,created_at,last_message_at,description,announcement_only) VALUES ('group',?,?,?,?,?,?,?,?)",
                                        (slug, slug, int(payload.is_public), user['id'], stamp, stamp, payload.description.strip(), int(payload.announcement_only)))
                    cid = cursor.lastrowid
                    db.execute("INSERT INTO members VALUES (?,?,'owner',?,0)", (cid, user['id'], stamp))
                    db.executemany("INSERT OR IGNORE INTO members VALUES (?,?,'member',?,0)", [(cid, ident, stamp) for ident in targets])
            except sqlite3.IntegrityError:
                raise HTTPException(409, 'A channel already uses that name.')
            f.sync_team(db, user)
            await f.refresh_group(db, cid)
            return {'conversation': f.serialize_conversation(db, cid, user['id'])}

        @app.get('/api/groups/public')
        def public_channels(query: str = Query('', max_length=80), user=Depends(current_user), db=Depends(get_db)):
            rows = db.execute("SELECT c.id,c.name,COUNT(m.user_id) member_count,1 joined FROM conversations c JOIN members m ON m.conversation_id=c.id WHERE c.kind='group' AND c.is_dm=0 AND c.is_public=1 GROUP BY c.id ORDER BY c.name").fetchall()
            return {'groups': [dict(row) for row in rows if query.lower().strip() in row['name'].lower()]}

        @app.post('/api/groups/{conversation_id}/join')
        def join(conversation_id: int, user=Depends(current_user), db=Depends(get_db)):
            group = db.execute("SELECT * FROM conversations WHERE id=? AND kind='group' AND is_public=1 AND is_dm=0", (conversation_id,)).fetchone()
            if not group:
                raise HTTPException(404, 'This private conversation requires an invitation.')
            return {'conversation': f.serialize_conversation(db, conversation_id, user['id'])}

        @app.post('/api/conversations/{conversation_id}/members')
        async def invite(conversation_id: int, payload: DirectMembers, user=Depends(current_user), db=Depends(get_db)):
            f.group(db, conversation_id, user)
            targets = {target['id']: target for target in (f.active_target(db, ident) for ident in ([payload.user_id] + payload.user_ids) if ident.strip())}
            if not targets or len(targets) > 30:
                raise HTTPException(400, 'Choose 1–30 team members to invite.')
            with db:
                for ident in targets:
                    db.execute("INSERT OR IGNORE INTO members VALUES (?,?,'member',?,0)", (conversation_id, ident, int(time.time())))
                    db.execute('DELETE FROM group_bans WHERE conversation_id=? AND user_id=?', (conversation_id, ident))
                db.execute('UPDATE conversations SET direct_key=NULL WHERE id=? AND is_dm=1', (conversation_id,))
            await f.refresh_group(db, conversation_id)
            return {'conversation': f.serialize_conversation(db, conversation_id, user['id'])}

        @app.patch('/api/groups/{conversation_id}')
        async def update(conversation_id: int, payload: ChannelInput, user=Depends(current_user), db=Depends(get_db)):
            group = f.group(db, conversation_id, user, manage=True)
            if group['is_dm'] and payload.is_public:
                raise HTTPException(400, 'Group direct messages stay private.')
            if group['system_key'] and (not payload.is_public or f.slug(payload.name) != group['system_key']):
                raise HTTPException(400, 'The four default team channels stay public with their original names.')
            if len(payload.description.strip()) > 500:
                raise HTTPException(400, 'Descriptions can contain up to 500 characters.')
            slug = None if group['is_dm'] else f.slug(payload.name)
            try:
                with db:
                    db.execute('UPDATE conversations SET name=?,channel_slug=?,description=?,is_public=?,announcement_only=? WHERE id=?',
                               (payload.name.strip() if group['is_dm'] else slug, slug, payload.description.strip(), int(payload.is_public), int(payload.announcement_only), conversation_id))
            except sqlite3.IntegrityError:
                raise HTTPException(409, 'A channel already uses that name.')
            f.sync_team(db, user)
            await f.refresh_group(db, conversation_id)
            return {'conversation': f.serialize_conversation(db, conversation_id, user['id'])}

        async def remove_member(cid, ident, user, db):
            group = f.group(db, cid, user)
            if group['is_public']:
                raise HTTPException(400, 'Team-wide channels include every enabled member.')
            f.member_row(db, cid, ident)
            others = [row[0] for row in db.execute('SELECT user_id FROM members WHERE conversation_id=? AND user_id!=? ORDER BY joined_at,user_id', (cid, ident))]
            files = set()
            with db:
                if not others:
                    files.update(row[0] for row in db.execute('SELECT file_path FROM messages WHERE conversation_id=? AND file_path IS NOT NULL', (cid,)))
                    files.update(row[0] for row in db.execute("SELECT file_path FROM scheduled_messages WHERE conversation_id=? AND file_path IS NOT NULL AND status!='sent'", (cid,)))
                    avatar = group['avatar_path']
                    if avatar:
                        files.add(avatar)
                    db.execute('DELETE FROM conversations WHERE id=?', (cid,))
                else:
                    db.execute('DELETE FROM members WHERE conversation_id=? AND user_id=?', (cid, ident))
                    if group['created_by'] == ident:
                        db.execute('UPDATE conversations SET created_by=? WHERE id=?', (others[0], cid))
                        db.execute("UPDATE members SET role='owner' WHERE conversation_id=? AND user_id=?", (cid, others[0]))
                    db.execute('UPDATE conversations SET direct_key=NULL WHERE id=? AND is_dm=1', (cid,))
            for key in files:
                (f.uploads / key).unlink(missing_ok=True)
            await f.refresh_group(db, cid, [ident])
            return {'ok': True}

        @app.delete('/api/groups/{conversation_id}/members/{target_id}')
        async def remove(conversation_id: int, target_id: int, user=Depends(current_user), db=Depends(get_db)):
            return await remove_member(conversation_id, target_id, user, db)

        @app.post('/api/groups/{conversation_id}/leave')
        async def leave(conversation_id: int, user=Depends(current_user), db=Depends(get_db)):
            return await remove_member(conversation_id, user['id'], user, db)

        def search(db, uid, query, before, start, end, cid=None):
            if start is not None and end is not None and start > end:
                raise HTTPException(400, 'The end date/time must be after the start.')
            q = query.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
            rows = db.execute('''SELECT m.id FROM messages m JOIN members mb ON mb.conversation_id=m.conversation_id
                WHERE mb.user_id=? AND (? IS NULL OR m.conversation_id=?) AND (? IS NULL OR m.id<?)
                AND (? IS NULL OR m.created_at>=?) AND (? IS NULL OR m.created_at<=?)
                AND (m.body LIKE ? ESCAPE '\\' OR COALESCE(m.file_name,'') LIKE ? ESCAPE '\\') ORDER BY m.id DESC LIMIT 51''',
                (uid, cid, cid, before, before, start, start, end, end, f'%{q}%', f'%{q}%')).fetchall()
            return {'messages': [f.serialize_message(db, row[0]) for row in rows[:50]], 'has_more': len(rows) > 50}

        @app.get('/api/search')
        def all_search(query: str = Query('', max_length=100), before: int | None = None, start: int | None = Query(None, ge=0), end: int | None = Query(None, ge=0), user=Depends(current_user), db=Depends(get_db)):
            return search(db, user['id'], query, before, start, end)

        @app.get('/api/conversations/{conversation_id}/search')
        def channel_search(conversation_id: int, query: str = Query('', max_length=100), before: int | None = None, start: int | None = Query(None, ge=0), end: int | None = Query(None, ge=0), user=Depends(current_user), db=Depends(get_db)):
            f.member_row(db, conversation_id, user['id'])
            return search(db, user['id'], query, before, start, end, conversation_id)

        @app.get('/api/conversations/{conversation_id}/messages')
        def messages(conversation_id: int, before: int | None = None, after: int | None = None, around: int | None = None, user=Depends(current_user), db=Depends(get_db)):
            f.member_row(db, conversation_id, user['id'])
            if sum(value is not None for value in (before, after, around)) > 1:
                raise HTTPException(400, 'Choose one history cursor.')
            if around is not None:
                target = db.execute('SELECT thread_root_id FROM messages WHERE id=? AND conversation_id=?', (around, conversation_id)).fetchone()
                if not target:
                    raise HTTPException(404, 'Message not found.')
                around = target['thread_root_id'] or around
                rows = db.execute('SELECT id FROM messages WHERE conversation_id=? AND thread_root_id IS NULL AND id<=? ORDER BY id DESC LIMIT 25', (conversation_id, around)).fetchall()[::-1]
                rows += db.execute('SELECT id FROM messages WHERE conversation_id=? AND thread_root_id IS NULL AND id>? ORDER BY id LIMIT 25', (conversation_id, around)).fetchall()
            elif after is not None:
                rows = db.execute('SELECT id FROM messages WHERE conversation_id=? AND thread_root_id IS NULL AND id>? ORDER BY id LIMIT 100', (conversation_id, after)).fetchall()
            else:
                rows = db.execute('SELECT id FROM messages WHERE conversation_id=? AND thread_root_id IS NULL AND (? IS NULL OR id<?) ORDER BY id DESC LIMIT 50', (conversation_id, before, before)).fetchall()[::-1]
            return {'messages': [f.serialize_message(db, row[0]) for row in rows]}

        @app.get('/api/conversations/{conversation_id}/threads/{root_id}')
        def thread(conversation_id: int, root_id: int, after: int = 0, before: int | None = None, user=Depends(current_user), db=Depends(get_db)):
            f.member_row(db, conversation_id, user['id'])
            root_id = f.root_for(db, conversation_id, root_id)
            rows = db.execute('SELECT id FROM messages WHERE conversation_id=? AND thread_root_id=? AND id>? AND (? IS NULL OR id<?) ORDER BY id LIMIT 101', (conversation_id, root_id, after, before, before)).fetchall()
            return {'root': f.serialize_message(db, root_id), 'messages': [f.serialize_message(db, row[0]) for row in rows[:100]], 'has_more': len(rows) > 100}

        @app.post('/api/conversations/{conversation_id}/messages')
        async def send(conversation_id: int, body: str = Form(''), rich_body: str = Form(''), thread_root_id: int | None = Form(None), reply_to_id: int | None = Form(None), scheduled_at: int | None = Form(None, le=4102444800), file: UploadFile | None = File(None), user=Depends(current_user), db=Depends(get_db)):
            f.member_row(db, conversation_id, user['id'])
            f.require_posting(db, conversation_id, user)
            root = f.root_for(db, conversation_id, thread_root_id)
            if reply_to_id is not None:
                f.root_for(db, conversation_id, reply_to_id)
            body, rich_body = message_content(body, rich_body)
            if not body and (file is None or not file.filename):
                raise HTTPException(400, 'Write a message or attach a file.')
            if scheduled_at is not None and scheduled_at <= int(time.time()):
                raise HTTPException(400, 'Choose a future date and time.')
            attachment = await f.store_file(file)
            try:
                if scheduled_at is not None and attachment['file_expires_at'] and scheduled_at >= attachment['file_expires_at']:
                    raise HTTPException(400, 'Files over 25 MB expire 14 days after upload. Choose an earlier send time or a smaller file.')
                db.execute('BEGIN IMMEDIATE')
                with db:
                    # Uploading yields control; a peer may remove the sender or
                    # delete the thread while its file is being streamed.
                    f.member_row(db, conversation_id, user['id'])
                    f.require_posting(db, conversation_id, user)
                    root = f.root_for(db, conversation_id, root)
                    if reply_to_id is not None:
                        f.root_for(db, conversation_id, reply_to_id)
                    if scheduled_at is not None:
                        source = f.membership._find('id', user['site_member_id'])
                        if not source or source['disabled']:
                            raise HTTPException(401, 'Your team membership is no longer enabled.')
                        cursor = db.execute('''INSERT INTO scheduled_messages (conversation_id,sender_id,member_version,body,rich_body,thread_root_id,file_name,file_path,file_size,file_type,scheduled_at,created_at,file_expires_at)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)''', (conversation_id, user['id'], str(source['session_version']), body, rich_body, root, attachment['file_name'], attachment['file_path'], attachment['file_size'], attachment['file_type'], scheduled_at, int(time.time()), attachment['file_expires_at']))
                        return {'scheduled': {'id': cursor.lastrowid, 'scheduled_at': scheduled_at, 'status': 'queued'}}
                    mid = f.insert_message(db, conversation_id, user['id'], body, rich_body, root, attachment, reply_to_id)
            except BaseException:
                if attachment['file_path']:
                    (f.uploads / attachment['file_path']).unlink(missing_ok=True)
                raise
            message = f.serialize_message(db, mid)
            await f.broadcast(db, conversation_id, {'type': 'message', 'message': message})
            thread = f.serialize_message(db, root) if root else None
            if thread:
                await f.broadcast(db, conversation_id, {'type': 'message_update', 'message': thread})
            return {'message': message, 'thread': thread}

        @app.patch('/api/conversations/{conversation_id}/messages/{message_id}')
        async def edit(conversation_id: int, message_id: int, payload: dict, user=Depends(current_user), db=Depends(get_db)):
            f.member_row(db, conversation_id, user['id'])
            f.require_posting(db, conversation_id, user)
            row = db.execute('SELECT * FROM messages WHERE id=? AND conversation_id=?', (message_id, conversation_id)).fetchone()
            if not row:
                raise HTTPException(404, 'Message not found.')
            if row['sender_id'] != user['id']:
                raise HTTPException(403, 'You can only edit your own messages.')
            body, rich = message_content(payload.get('body', ''), payload.get('rich_body', ''))
            if not body and not row['file_name']:
                raise HTTPException(400, 'A message needs text or an attachment.')
            db.execute('UPDATE messages SET body=?,rich_body=?,edited_at=? WHERE id=?', (body, rich, int(time.time()), message_id))
            db.commit()
            message = f.serialize_message(db, message_id)
            await f.broadcast(db, conversation_id, {'type': 'message_update', 'message': message})
            return {'message': message}

        @app.delete('/api/conversations/{conversation_id}/messages/{message_id}')
        async def delete(conversation_id: int, message_id: int, user=Depends(current_user), db=Depends(get_db)):
            f.member_row(db, conversation_id, user['id'])
            row = db.execute('SELECT * FROM messages WHERE id=? AND conversation_id=?', (message_id, conversation_id)).fetchone()
            if not row:
                raise HTTPException(404, 'Message not found.')
            if row['sender_id'] != user['id']:
                kind = db.execute('SELECT kind FROM conversations WHERE id=?', (conversation_id,)).fetchone()[0]
                if kind == 'direct' or not f.can_manage(db, conversation_id, user):
                    raise HTTPException(403, 'Only the sender or a channel admin can delete this message.')
            files, ids = f.tree_files(db, [message_id])
            with db:
                db.execute('DELETE FROM messages WHERE id=?', (message_id,))
            for key in files:
                (f.uploads / key).unlink(missing_ok=True)
            await f.broadcast(db, conversation_id, {'type': 'message_deleted', 'conversation_id': conversation_id, 'message_id': message_id, 'message_ids': ids, 'thread_root_id': row['thread_root_id']})
            if row['thread_root_id']:
                await f.broadcast(db, conversation_id, {'type': 'message_update', 'message': f.serialize_message(db, row['thread_root_id'])})
            return {'ok': True}

        def attachment_row(db, mid, user):
            row = db.execute('SELECT * FROM messages WHERE id=? AND file_name IS NOT NULL', (mid,)).fetchone()
            if not row:
                raise HTTPException(404, 'Attachment not found.')
            f.member_row(db, row['conversation_id'], user['id'])
            if row['file_expires_at'] and row['file_expires_at'] <= int(time.time()):
                raise HTTPException(410, 'This attachment expired after 14 days and is no longer available.')
            if not row['file_path']:
                raise HTTPException(404, 'The attachment file is missing.')
            path = f.uploads / row['file_path']
            if not path.is_file():
                raise HTTPException(404, 'The attachment file is missing.')
            return row, path

        @app.get('/api/attachments/{message_id}')
        def download(message_id: int, preview: bool = False, user=Depends(current_user), db=Depends(get_db)):
            row, path = attachment_row(db, message_id, user)
            media = row['file_type'] or 'application/octet-stream'
            inline = preview and (media.startswith(('image/', 'video/', 'audio/')) or media == 'application/pdf')
            response = FileResponse(path, media_type=media if inline else 'application/octet-stream', filename=row['file_name'], content_disposition_type='inline' if inline else 'attachment')
            response.headers['Cache-Control'] = 'private, no-store'
            response.headers['Content-Security-Policy'] = "sandbox; default-src 'none'"
            return response

        @app.get('/api/attachments/{message_id}/preview')
        def text_preview(message_id: int, user=Depends(current_user), db=Depends(get_db)):
            row, path = attachment_row(db, message_id, user)
            header = path.open('rb')
            try:
                data = header.read(65537)
            finally:
                header.close()
            kind, _ = preview_kind(row['file_name'], data[:32])
            if kind != 'text' or b'\x00' in data:
                return {'kind': 'download', 'name': row['file_name']}
            return {'kind': 'text', 'name': row['file_name'], 'text': data[:65536].decode('utf-8', errors='replace'), 'truncated': len(data) > 65536}

        @app.get('/api/scheduled')
        def scheduled(user=Depends(current_user), db=Depends(get_db)):
            rows = db.execute('''SELECT s.id,s.conversation_id,s.body,s.rich_body,s.thread_root_id,s.file_name,s.file_size,s.file_expires_at,s.scheduled_at,s.status,s.error,s.message_id,c.name,c.is_dm
                FROM scheduled_messages s JOIN conversations c ON c.id=s.conversation_id WHERE s.sender_id=? AND s.status!='cancelled' ORDER BY s.scheduled_at DESC,s.id DESC LIMIT 100''', (user['id'],)).fetchall()
            return {'scheduled': [dict(row) for row in rows]}

        @app.delete('/api/scheduled/{schedule_id}')
        def cancel(schedule_id: int, user=Depends(current_user), db=Depends(get_db)):
            db.execute('BEGIN IMMEDIATE')
            row = db.execute('SELECT * FROM scheduled_messages WHERE id=? AND sender_id=?', (schedule_id, user['id'])).fetchone()
            if not row:
                db.rollback()
                raise HTTPException(404, 'Scheduled message not found.')
            if row['status'] not in ('queued', 'failed'):
                db.rollback()
                raise HTTPException(409, 'This message has already been sent or cancelled.')
            db.execute("UPDATE scheduled_messages SET status='cancelled',file_path=NULL WHERE id=?", (schedule_id,))
            db.commit()
            if row['file_path']:
                (f.uploads / row['file_path']).unlink(missing_ok=True)
            return {'ok': True}

        @app.patch('/api/scheduled/{schedule_id}')
        def reschedule(schedule_id: int, payload: RescheduleInput, user=Depends(current_user), db=Depends(get_db)):
            if payload.scheduled_at <= int(time.time()):
                raise HTTPException(400, 'Choose a future date and time.')
            row = db.execute('SELECT * FROM scheduled_messages WHERE id=? AND sender_id=?', (schedule_id, user['id'])).fetchone()
            if not row:
                raise HTTPException(404, 'Scheduled message not found.')
            f.member_row(db, row['conversation_id'], user['id'])
            f.require_posting(db, row['conversation_id'], user)
            if row['file_expires_at'] and payload.scheduled_at >= row['file_expires_at']:
                raise HTTPException(400, 'Choose a send time before this attachment expires, or create a new message to upload it again.')
            source = f.membership._find('id', user['site_member_id'])
            cursor = db.execute("UPDATE scheduled_messages SET scheduled_at=?,member_version=?,status='queued',error=NULL WHERE id=? AND status IN ('queued','failed')", (payload.scheduled_at, str(source['session_version']), schedule_id))
            db.commit()
            if not cursor.rowcount:
                raise HTTPException(409, 'This message has already been sent or cancelled.')
            return {'ok': True}
