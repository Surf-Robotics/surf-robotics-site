"""Administrator console: accounts, protected backups, health, and audit history."""
import hashlib
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, send_file, session
from filelock import Timeout

from . import auth
from .backup import create_backup, create_database_backup, digest
from .db import get_db, storage_lock

bp = Blueprint('admin_panel', __name__)
BACKUP_NAME = re.compile(r'surfbots-(full|database)-\d{8}T\d{6}Z-[a-f0-9]{12}\.(?:tar\.gz|sqlite3)')
EVENT_LABELS = {
    'admin_login': 'Administrator signed in', 'admin_logout': 'Administrator signed out',
    'create_account': 'Account created', 'change_email': 'Member email updated',
    'set_password': 'Member password reset', 'remove_password': 'Member password removed',
    'delete_account': 'Account deleted', 'disable_account': 'Account disabled',
    'enable_account': 'Account enabled', 'revoke_sessions': 'Member sessions revoked',
    'revoke_all_sessions': 'All member sessions revoked', 'admin_password_changed': 'Administrator password changed',
    'backup_created': 'Backup created', 'backup_deleted': 'Backup deleted', 'system_check': 'System checks completed',
}


def audit(action, target='', details=''):
    # Never record passwords, password hashes, session cookies, or signing secrets.
    get_db().execute('INSERT INTO admin_events(action,target,details) VALUES(?,?,?)', (action, target, details))


@bp.app_template_filter('admin_time')
def display_time(value):
    if isinstance(value, (int, float)):
        parsed = datetime.fromtimestamp(value, timezone.utc)
    else:
        parsed = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(ZoneInfo('America/Los_Angeles')).strftime('%b %d, %Y %I:%M %p %Z')


@bp.app_template_filter('file_size')
def file_size(value):
    size = float(value)
    for unit in ('B', 'KB', 'MB', 'GB', 'TB'):
        if size < 1024 or unit == 'TB':
            return f'{size:,.1f} {unit}'
        size /= 1024


def recent_events(limit=12):
    return [dict(row, label=EVENT_LABELS.get(row['action'], row['action'])) for row in get_db().execute('SELECT * FROM admin_events ORDER BY id DESC LIMIT ?', (limit,))]


def account_counts():
    row = get_db().execute('SELECT COUNT(*) total, SUM(disabled=0 AND password_hash IS NOT NULL) active, SUM(disabled=1) disabled, SUM(password_hash IS NULL) without_password FROM users').fetchone()
    return {key: row[key] or 0 for key in row.keys()}


def backup_directory():
    return Path(current_app.config['DATA_DIR']) / 'backups'


def archive_path(name):
    if not BACKUP_NAME.fullmatch(name):
        abort(404)
    directory = backup_directory().resolve()
    path = directory / name
    if path.is_symlink() or path.resolve().parent != directory or not path.is_file():
        abort(404)
    return path


def archive_list():
    directory = backup_directory()
    if not directory.exists():
        return []
    values = []
    for path in directory.iterdir():
        if not path.is_symlink() and path.is_file() and BACKUP_NAME.fullmatch(path.name):
            stat = path.stat()
            values.append(dict(name=path.name, size=stat.st_size, created=stat.st_mtime, kind='Full website' if '-full-' in path.name else 'Database only'))
    return sorted(values, key=lambda value: value['name'], reverse=True)


def console(template, **context):
    return render_template('admin/' + template, **context)


@bp.get('/admin')
@auth.admin_required
def dashboard():
    db = get_db()
    counts = {table: db.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0] for table in ('posts', 'robots', 'seasons', 'materials', 'outreach_responses', 'assets', 'pages', 'whiteboards')}
    counts['drafts'] = db.execute("SELECT COUNT(*) FROM posts WHERE status='draft' OR draft IS NOT NULL").fetchone()[0]
    return console('dashboard.html', counts=counts, accounts=account_counts(), events=recent_events(), backup_count=len(archive_list()))


def authenticate_admin(destination='/admin'):
    if not auth.login_admin(request.form.get('admin_password', '')):
        return console('login.html', error='Administrator password was incorrect. Please try again.'), 401
    audit('admin_login')
    return redirect(destination)


@bp.route('/admin/login', methods=['GET', 'POST'])
def login():
    if g.admin:
        return redirect('/admin')
    if request.method == 'POST':
        return authenticate_admin()
    return console('login.html')


@bp.post('/admin/logout')
@auth.admin_required
def logout():
    audit('admin_logout')
    session.clear()
    return redirect('/admin/login')


def validate_email(value):
    value = value.strip().lower()
    if len(value) > 254 or not re.fullmatch(r'[^\s@]+@[^\s@]+\.[^\s@]+', value):
        raise ValueError('Enter a valid email address.')
    return value


def manage_user(form):
    db = get_db()
    action = form.get('action', '')
    target = None
    if form.get('user_id'):
        target = db.execute('SELECT * FROM users WHERE id=?', (form['user_id'],)).fetchone()
    elif form.get('account_id'):
        target = db.execute('SELECT * FROM users WHERE email_hash=?', (form['account_id'],)).fetchone()
    if action != 'create_account' and target is None:
        raise ValueError('That member account no longer exists.')
    if action in {'create_account', 'change_email'}:
        email = validate_email(form.get('email', ''))
        email_hash = hashlib.sha256(email.encode()).hexdigest()
        duplicate = db.execute('SELECT id FROM users WHERE email_hash=?', (email_hash,)).fetchone()
        if duplicate and (target is None or duplicate['id'] != target['id']):
            raise ValueError('An account with that email already exists.')
        if action == 'create_account':
            password = form.get('new_password', '')
            password_hash = auth.new_hash(password) if password else None
            db.execute('INSERT INTO users(id,email,email_hash,password_hash) VALUES(?,?,?,?)', (uuid.uuid4().hex, email, email_hash, password_hash))
            audit(action, email)
            return 'Member account created.'
        db.execute('UPDATE users SET email=?,email_hash=?,session_version=? WHERE id=?', (email, email_hash, str(int(target['session_version']) + 1), target['id']))
        audit(action, email, 'Previous email: ' + target['email'])
        return 'Member email updated. Existing sessions were revoked.'
    version = str(int(target['session_version']) + 1)
    if action == 'set_password':
        db.execute('UPDATE users SET password_hash=?,session_version=? WHERE id=?', (auth.new_hash(form.get('new_password', '')), version, target['id']))
        message = 'Member password saved. Existing sessions were revoked.'
    elif action == 'remove_password':
        db.execute('UPDATE users SET password_hash=NULL,session_version=? WHERE id=?', (version, target['id']))
        message = 'Password removed. This account cannot sign in until a password is set.'
    elif action in {'disable_account', 'enable_account'}:
        db.execute('UPDATE users SET disabled=?,session_version=? WHERE id=?', (int(action == 'disable_account'), version, target['id']))
        message = 'Account disabled and sessions revoked.' if action == 'disable_account' else 'Account enabled. A password must be set before the member can sign in.'
    elif action == 'revoke_sessions':
        db.execute('UPDATE users SET session_version=? WHERE id=?', (version, target['id']))
        message = 'Member sessions revoked. They can sign in again using their current password.'
    elif action == 'delete_account':
        db.execute('DELETE FROM users WHERE id=?', (target['id'],))
        message = 'Member account and its saved whiteboard deleted.'
    else:
        raise ValueError('Choose a valid account action.')
    audit(action, target['email'])
    return message


@bp.route('/admin/users', methods=['GET', 'POST'])
@auth.admin_required
def users():
    if request.method == 'POST':
        try:
            message = manage_user(request.form)
        except ValueError as error:
            return users_page(str(error)), 400
        flash(message)
        return redirect('/admin/users')
    return users_page()


def users_page(error=''):
    values = [dict(row) for row in get_db().execute('SELECT id,email,disabled,password_hash IS NOT NULL AS has_password FROM users ORDER BY email')]
    return console('users.html', users=values, accounts=account_counts(), error=error)


@bp.route('/admin-password-setter', methods=['GET', 'POST'])
def legacy_accounts():
    if request.method == 'GET':
        return redirect('/admin/users' if g.admin else '/admin/login')
    if not g.admin:
        if request.form.get('action') == 'admin_login':
            return authenticate_admin('/admin/users')
        abort(403)
    if request.form.get('action') == 'admin_logout':
        return logout()
    return users()


@bp.get('/admin/backups')
@auth.admin_required
def backups():
    return console('backups.html', archives=archive_list())


@bp.post('/admin/backups/create')
@auth.admin_required
def create_archive():
    # This endpoint is excluded from the automatic request write transaction.
    # The backup functions acquire the shared storage lock and snapshot committed data.
    kind = request.form.get('kind', '')
    if kind not in {'full', 'database'}:
        raise ValueError('Choose a full website or database-only backup.')
    extension = 'tar.gz' if kind == 'full' else 'sqlite3'
    name = f"surfbots-{kind}-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:12]}.{extension}"
    try:
        with tempfile.TemporaryDirectory(prefix='surf-admin-backup-') as temporary:
            output = Path(temporary) / name
            creator = create_backup if kind == 'full' else create_database_backup
            creator(current_app.config['DATA_DIR'], output)
            with storage_lock():
                directory = backup_directory()
                directory.mkdir(parents=True, exist_ok=True)
                pending = directory / ('.pending-' + uuid.uuid4().hex)
                try:
                    shutil.copyfile(output, pending)
                    pending.chmod(0o600)
                    os.replace(pending, directory / name)
                finally:
                    pending.unlink(missing_ok=True)
                audit('backup_created', name, 'Full website' if kind == 'full' else 'Database only')
    except (OSError, sqlite3.Error, Timeout, ValueError):
        current_app.logger.exception('Administrator backup creation failed')
        return console('backups.html', archives=archive_list(), error='The backup could not be created. Check available storage and try again.'), 503
    flash('Backup created. Download a copy to keep outside this server.')
    return redirect('/admin/backups')


@bp.get('/admin/backups/download/<name>')
@auth.admin_required
def download_archive(name):
    return send_file(archive_path(name), as_attachment=True, download_name=name, mimetype='application/octet-stream', conditional=True)


@bp.post('/admin/backups/delete')
@auth.admin_required
def delete_archive():
    path = archive_path(request.form.get('name', ''))
    audit('backup_deleted', path.name)
    g.setdefault('delete_after_commit', []).append(path)
    flash('Server backup deleted.')
    return redirect('/admin/backups')


def system_details():
    directory = Path(current_app.config['DATA_DIR'])
    database = Path(current_app.config['DATABASE'])
    asset_stats = get_db().execute('SELECT COUNT(*) count, COALESCE(SUM(size),0) bytes FROM assets').fetchone()
    return dict(database_bytes=sum(path.stat().st_size for path in (database, Path(str(database)+'-wal'), Path(str(database)+'-shm')) if path.exists()),
                assets=dict(asset_stats), disk_free=shutil.disk_usage(directory).free,
                backup_bytes=sum(item['size'] for item in archive_list()),
                versions=[row[0] for row in get_db().execute('SELECT version FROM schema_migrations ORDER BY version')])


@bp.route('/admin/system', methods=['GET', 'POST'])
@auth.admin_required
def system():
    result = None
    if request.method == 'POST':
        if request.form.get('action') != 'check':
            abort(400)
        db = get_db()
        integrity = [row[0] for row in db.execute('PRAGMA integrity_check')]
        relationships = len(db.execute('PRAGMA foreign_key_check').fetchall())
        missing, changed = [], []
        directory = Path(current_app.config['DATA_DIR']).resolve()
        for row in db.execute('SELECT name,path,checksum FROM assets'):
            path = (directory / row['path']).resolve()
            if directory not in path.parents or not path.is_file():
                missing.append(row['name'])
            elif request.form.get('verify_media') == '1' and digest(path) != row['checksum']:
                changed.append(row['name'])
        result = dict(ok=integrity == ['ok'] and relationships == 0 and not missing and not changed,
                      integrity=integrity, relationships=relationships, missing=missing, changed=changed,
                      checksums=request.form.get('verify_media') == '1')
        audit('system_check', details=f"Database: {integrity[0]}; relationship errors: {relationships}; missing media: {len(missing)}; changed media: {len(changed)}")
    return console('system.html', info=system_details(), result=result)


@bp.route('/admin/security', methods=['GET', 'POST'])
@auth.admin_required
def security():
    if request.method == 'POST':
        action = request.form.get('action')
        current = get_db().execute('SELECT * FROM administrators WHERE id=1').fetchone()
        if not auth.password_matches(current['password_hash'], request.form.get('current_password', '')):
            return console('security.html', error='Current administrator password was incorrect.'), 400
        if action == 'change_admin_password':
            password = request.form.get('new_password', '')
            if password != request.form.get('confirm_password'):
                return console('security.html', error='The new passwords do not match.'), 400
            try:
                password_hash = auth.new_hash(password)
            except ValueError as error:
                return console('security.html', error=str(error)), 400
            version = current['session_version'] + 1
            get_db().execute('UPDATE administrators SET password_hash=?,session_version=? WHERE id=1', (password_hash, version))
            session['admin_version'] = version
            session.pop('csrf', None)
            audit('admin_password_changed')
            flash('Administrator password updated. Other administrator sessions were revoked.')
        elif action == 'revoke_all_sessions':
            rows = get_db().execute('SELECT id,session_version FROM users').fetchall()
            get_db().executemany('UPDATE users SET session_version=? WHERE id=?', [(str(int(row['session_version'])+1), row['id']) for row in rows])
            audit('revoke_all_sessions', details=f'{len(rows)} member accounts')
            flash('All member sessions revoked. Members can sign in again with their current passwords.')
        else:
            abort(400)
        return redirect('/admin/security')
    return console('security.html')


@bp.get('/admin/activity')
@auth.admin_required
def activity():
    return console('activity.html', events=recent_events(200))
