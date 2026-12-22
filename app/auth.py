"""Member/admin sessions, password upgrades, and CSRF protection."""
import hashlib
import hmac
import re
import secrets
import time
from functools import wraps
from datetime import datetime, timedelta, timezone
from flask import abort, g, redirect, request, session
from flask.sessions import SecureCookieSessionInterface
from itsdangerous import BadSignature
from werkzeug.security import check_password_hash, generate_password_hash
from .db import get_db


WORKSHOP_PENDING_LIFETIME = timedelta(hours=24)


def session_lifetime(app, values):
    if values.get('remember_device'):
        return timedelta(days=14)
    # Only an anonymous registration may extend its session. Privileged and
    # signed-in sessions retain the normal member lifetime.
    if (values.get('workshop_pending') and not values.get('user_id')
            and not values.get('workshop_user_id') and 'admin_version' not in values):
        return WORKSHOP_PENDING_LIFETIME
    return app.permanent_session_lifetime


class MemberSessionInterface(SecureCookieSessionInterface):
    """Use a short default session and extend it only when requested at sign-in."""
    def open_session(self, app, request):
        serializer = self.get_signing_serializer(app)
        if serializer is None:
            return None
        cookie = request.cookies.get(self.get_cookie_name(app))
        if not cookie:
            return self.session_class()
        try:
            values = serializer.loads(cookie, max_age=int(timedelta(days=14).total_seconds()))
            lifetime = session_lifetime(app, values)
            if lifetime < timedelta(days=14):
                values = serializer.loads(cookie, max_age=int(lifetime.total_seconds()))
            return self.session_class(values)
        except BadSignature:
            return self.session_class()

    def get_expiration_time(self, app, session):
        if not session.permanent:
            return None
        lifetime = session_lifetime(app, session)
        return datetime.now(timezone.utc) + lifetime

def has_full_member_access(user=None):
    user = user if user is not None else g.get('user')
    # All enabled accounts created or enabled by an administrator are authorized
    # team members. Authentication and the active-account check happen separately.
    return bool(user)


def basic_member_path_allowed(path, method, user):
    if path in {'/team', '/team.html', '/members', '/members.html', '/logout'}:
        return True
    if path == '/team-todo':
        return method == 'GET'
    if path in {'/team-todo/add', '/team-todo/toggle'}:
        return method == 'POST'
    if path in {'/blog/edit', '/blog/edit.html'}:
        return method == 'GET'
    if path in {'/publish', '/delete-post'}:
        return method == 'POST'
    if path == '/manage-blog-comment':
        return method == 'POST' and request.form.get('action') in {'reply', 'edit_reply'}
    if path in {'/blog', '/blog.html'} and request.host.split(':')[0].lower() == 'team.surfbots.org':
        return method == 'GET'
    if path in {'/materials', '/materials.html', '/materials/request', '/materials/export'}:
        return method == 'GET'
    if path == '/submit-material':
        return method == 'POST'
    if path in {'/outreach-responses', '/outreach-responses.html'}:
        return method == 'GET'
    if path == '/delete-outreach-response':
        return method == 'POST'
    if path in {'/whiteboard', '/whiteboard.html'}:
        return method == 'GET'
    if path == '/api/whiteboard':
        return method in {'GET', 'PUT'}
    return False


def csrf_token():
    if 'csrf' not in session:
        session['csrf'] = secrets.token_urlsafe(32)
    return session['csrf']


def load_principals():
    db = get_db()
    g.user = None
    g.workshop_user = None
    g.admin = False
    g.member_full_access = False
    if session.get('user_id'):
        row = db.execute('SELECT * FROM users WHERE id=?', (session['user_id'],)).fetchone()
        if row and not row['disabled'] and str(row['session_version']) == str(session.get('user_version')):
            g.user = dict(row)
            g.member_full_access = has_full_member_access(g.user)
    if session.get('workshop_user_id'):
        row = db.execute('SELECT * FROM workshop_accounts WHERE id=?', (session['workshop_user_id'],)).fetchone()
        if row and str(row['session_version']) == str(session.get('workshop_user_version')):
            g.workshop_user = dict(row)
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
        if not has_full_member_access(g.user) and not basic_member_path_allowed(request.path.rstrip('/') or '/', request.method, g.user):
            abort(403, 'This feature is limited to authorized member accounts.')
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


def login_member(email, password, remember_device=False):
    email_hash = hashlib.sha256(email.strip().lower().encode()).hexdigest()
    row = get_db().execute('SELECT * FROM users WHERE email_hash=?', (email_hash,)).fetchone()
    if not row or row['disabled'] or not password_matches(row['password_hash'], password):
        return False
    if re.fullmatch(r'[0-9a-f]{64}', row['password_hash']):
        get_db().execute('UPDATE users SET password_hash=? WHERE id=?', (generate_password_hash(password, method='scrypt'), row['id']))
    session.clear()
    session.permanent = True
    session['user_id'], session['user_version'] = row['id'], row['session_version']
    if remember_device:
        session['remember_device'] = True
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
