"""Persistence for editable content. SQL table names come only from this module."""
import hashlib
import json
import re
import uuid
from flask import g, has_request_context, request
from .db import get_db

COLLECTIONS = {'posts', 'robots', 'materials', 'outreach_responses'}


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))


def setting(key, default=None):
    row = get_db().execute('SELECT value FROM settings WHERE key=?', (key,)).fetchone()
    return json.loads(row[0]) if row else default


def set_setting(key, value):
    get_db().execute('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', (key, encode(value)))


def sync_assets(kind, ident, data, public=True):
    db = get_db()
    db.execute('DELETE FROM asset_links WHERE owner_kind=? AND owner_id=?', (kind, ident))
    serialized = encode(data)
    ids = set(re.findall(r'/media/([a-f0-9]{32})', serialized))
    for row in db.execute('SELECT url, asset_id FROM asset_aliases'):
        if row['url'] in serialized:
            ids.add(row['asset_id'])
    for asset_id in ids:
        if db.execute('SELECT 1 FROM assets WHERE id=?', (asset_id,)).fetchone():
            db.execute('INSERT INTO asset_links VALUES(?,?,?,?)', (kind, ident, asset_id, int(public)))


def page(slug, draft=None):
    row = get_db().execute('SELECT payload,draft FROM pages WHERE slug=?', (slug,)).fetchone()
    if not row:
        return {}
    if draft is None:
        draft = has_request_context() and (request.path.endswith('/edit') or request.path.startswith(('/preview/', '/save-')))
    return json.loads(row['draft'] if draft and row['draft'] else row['payload'])


def save_page(slug, value, draft=False):
    db = get_db()
    if draft:
        db.execute("INSERT INTO pages(slug,payload,draft) VALUES(?,'{}',?) ON CONFLICT(slug) DO UPDATE SET draft=excluded.draft,version=pages.version+1", (slug, encode(value)))
    else:
        db.execute('INSERT INTO pages(slug,payload) VALUES(?,?) ON CONFLICT(slug) DO UPDATE SET payload=excluded.payload,draft=NULL,version=pages.version+1', (slug, encode(value)))
    sync_assets('page', slug, page(slug, False), slug != 'team')
    row = db.execute('SELECT draft FROM pages WHERE slug=?', (slug,)).fetchone()
    sync_assets('page-draft', slug, json.loads(row[0]) if row[0] else {}, False)


def records(table, published=False):
    assert table in COLLECTIONS
    order = 'submitted_at DESC' if table == 'outreach_responses' else 'position'
    where = " WHERE status='published'" if table == 'posts' and published else ''
    columns = 'payload,draft' if table=='posts' else 'payload'
    return [json.loads(row['draft'] if table=='posts' and not published and row['draft'] else row['payload']) for row in get_db().execute(f'SELECT {columns} FROM {table}{where} ORDER BY {order}')]


def record(table, ident):
    assert table in COLLECTIONS
    columns = 'payload,draft' if table=='posts' else 'payload'
    row = get_db().execute(f'SELECT {columns} FROM {table} WHERE id=?', (ident,)).fetchone()
    return json.loads(row['draft'] if table=='posts' and row['draft'] else row['payload']) if row else None


def save_records(table, values):
    assert table in COLLECTIONS
    db = get_db()
    remaining = {row[0] for row in db.execute(f'SELECT id FROM {table}')} - {item['id'] for item in values}
    for ident in remaining:
        db.execute(f'DELETE FROM {table} WHERE id=?', (ident,))
        db.execute('DELETE FROM asset_links WHERE owner_kind=? AND owner_id=?', (table, ident))
        if table=='posts':
            db.execute("DELETE FROM asset_links WHERE owner_kind='post-draft' AND owner_id=?", (ident,))
    for index, item in enumerate(values):
        data = dict(item)
        if table == 'posts':
            data.setdefault('status', 'published')
            existing=db.execute('SELECT status FROM posts WHERE id=?', (data['id'],)).fetchone()
            if data['status']=='draft' and existing and existing['status']=='published':
                db.execute('UPDATE posts SET draft=?,position=? WHERE id=?',(encode(data),index,data['id']))
            else:
                db.execute('INSERT INTO posts(id,title,date,category,status,position,payload) VALUES(?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,date=excluded.date,category=excluded.category,status=excluded.status,position=excluded.position,payload=excluded.payload,draft=NULL', (data['id'], data['title'], data['date'], data['category'], data['status'], index, encode(data)))
        elif table == 'robots':
            db.execute('INSERT INTO robots VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET position=excluded.position,payload=excluded.payload', (data['id'], index, encode(data)))
        elif table == 'materials':
            if data.get('ordered') not in ('Yes', 'No', 'Out of stock', 'Declined'):
                data['ordered'] = 'No'
            db.execute('INSERT INTO materials VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET status=excluded.status,position=excluded.position,payload=excluded.payload', (data['id'], data['ordered'], index, encode(data)))
        else:
            db.execute('INSERT INTO outreach_responses VALUES(?,?,?,?) ON CONFLICT(id) DO UPDATE SET kind=excluded.kind,submitted_at=excluded.submitted_at,payload=excluded.payload', (data['id'], data['kind'], data['submitted_at'], encode(data)))
        if table=='posts':
            saved=db.execute('SELECT payload,status,draft FROM posts WHERE id=?',(data['id'],)).fetchone()
            sync_assets('posts',data['id'],json.loads(saved['payload']),saved['status']=='published')
            sync_assets('post-draft',data['id'],json.loads(saved['draft']) if saved['draft'] else {},False)
        else:
            sync_assets(table, data['id'], data, table=='robots')


def accounts():
    return [dict(row) for row in get_db().execute('SELECT * FROM users ORDER BY email')]


def save_accounts(values):
    db = get_db()
    previous = {row['email_hash']: row['id'] for row in db.execute('SELECT id,email_hash FROM users')}
    ids = set()
    for item in values:
        ident = item.get('id') or previous.get(item['email_hash']) or uuid.uuid4().hex
        ids.add(ident)
        db.execute('INSERT INTO users(id,email,email_hash,password_hash,session_version,disabled) VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET email=excluded.email,email_hash=excluded.email_hash,password_hash=excluded.password_hash,session_version=excluded.session_version,disabled=excluded.disabled', (ident, item.get('email', ''), item['email_hash'], item.get('password_hash'), str(item.get('session_version', 0)), int(bool(item.get('disabled', False)))))
    for row in db.execute('SELECT id FROM users').fetchall():
        if row[0] not in ids:
            db.execute('DELETE FROM users WHERE id=?', (row[0],))


def season(ident=None, draft=None):
    if ident is None and has_request_context():
        ident = request.form.get('season_id') or request.args.get('season_id') or request.args.get('season')
    ident = ident or setting('active_season')
    row = get_db().execute('SELECT payload,draft FROM seasons WHERE id=?', (ident,)).fetchone()
    if not row:
        return {}
    if draft is None:
        draft = has_request_context() and (request.path.endswith('/edit') or request.path.startswith(('/preview/', '/save-')))
    return json.loads(row['draft'] if draft and row['draft'] else row['payload'])


def save_season(data, ident=None, draft=False):
    ident = ident or (request.form.get('season_id') if has_request_context() else None) or setting('active_season') or uuid.uuid4().hex
    db = get_db()
    if has_request_context() and request.path=='/save-season' and not db.execute('SELECT 1 FROM seasons WHERE id=?',(ident,)).fetchone():
        raise ValueError('That season no longer exists. Reload the season editor.')
    if draft:
        db.execute("UPDATE seasons SET draft=? WHERE id=?", (encode(data), ident))
    else:
        db.execute('INSERT INTO seasons(id,label,payload) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET label=excluded.label,payload=excluded.payload,draft=NULL', (ident, data.get('season_short', ''), encode(data)))
    sync_assets('season', ident, season(ident, False), True)
    sync_assets('season-draft', ident, season(ident, True), False)
    if not setting('active_season'):
        set_setting('active_season', ident)
    return ident
