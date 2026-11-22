"""Member/admin sessions, password upgrades, and CSRF protection."""
import hashlib
import hmac
import re
import secrets
import time
from functools import wraps
from flask import abort, g, redirect, request, session
from werkzeug.security import check_password_hash, generate_password_hash
from .db import get_db


def csrf_token():
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(32)
    return session['csrf']


def load_principals():
    db = get_db()
    g.user = None
    g.admin = False
    if session.get('user_id'):
        row = db.execute('SELECT * FROM users WHERE id=?', (session['user_id'],)).fetchone()
        if row and row['password_hash'] and not row['disabled'] and str(row['session_version']) == str(session.get('user_version')):
            g.user = dict(row)
    if 'admin_version' in session:
        row = db.execute('SELECT session_version FROM administrators WHERE id=1').fetchone()
        g.admin = bool(row and row[0] == session['admin_version'])


def member_required(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        if not g.user:
            if request.path.startswith('/api/'):
                abort(401, 'Please sign in again.')
            return redirect('/team')
        return function(*args, **kwargs)
    return wrapped


def admin_required(function):
    @wraps(function)
    def wrapped(*args, **kwargs):
        if not g.admin:
            if request.method != 'GET':
                abort(403, 'Administrator sign-in is required.')
            return redirect('/admin/login')
        return function(*args, **kwargs)
    return wrapped


def password_matches(stored, candidate):
    if not stored or not isinstance(candidate, str) or not candidate or len(candidate) > 1024:
        return False
    if re.fullmatch(r'[0-9a-f]{64}', stored):
        return hmac.compare_digest(stored, hashlib.sha256(candidate.encode()).hexdigest())
    try:
        return check_password_hash(stored, candidate)
    except ValueError:
        return False


def new_hash(password):
    if not 8 <= len(password) <= 1024:
        raise ValueError('Passwords must contain between 8 and 1024 characters.')
    return generate_password_hash(password, method='scrypt')


def throttle_login():
    # Run before the request's transaction: failed login responses must still count.
    key = hashlib.sha256((request.remote_addr or 'unknown').encode()).hexdigest()
    now = int(time.time())
    db = get_db()
    db.execute('DELETE FROM login_attempts WHERE started_at<?', (now-900,))
    row = db.execute('SELECT attempts FROM login_attempts WHERE key=?', (key,)).fetchone()
    if row and row[0] >= 30:
        abort(429, 'Too many sign-in attempts. Please try again in 15 minutes.')
    db.execute('INSERT INTO login_attempts VALUES(?,1,?) ON CONFLICT(key) DO UPDATE SET attempts=attempts+1', (key, now))


def login_member(email, password):
    email_hash = hashlib.sha256(email.strip().lower().encode()).hexdigest()
    row = get_db().execute('SELECT * FROM users WHERE email_hash=?', (email_hash,)).fetchone()
    if not row or row['disabled'] or not password_matches(row['password_hash'], password):
        return False
    if re.fullmatch(r'[0-9a-f]{64}', row['password_hash']):
        get_db().execute('UPDATE users SET password_hash=? WHERE id=?', (generate_password_hash(password, method='scrypt'), row['id']))
    session.clear()
    session.permanent = True
    session['user_id'], session['user_version'] = row['id'], row['session_version']
    return True


def login_admin(password):
    row = get_db().execute('SELECT * FROM administrators WHERE id=1').fetchone()
    if not row or not password_matches(row['password_hash'], password):
        return False
    if re.fullmatch(r'[0-9a-f]{64}', row['password_hash']):
        get_db().execute('UPDATE administrators SET password_hash=? WHERE id=1', (generate_password_hash(password, method='scrypt'),))
    session.clear()
    session.permanent = True
    session['admin_version'] = row['session_version']
    return True
