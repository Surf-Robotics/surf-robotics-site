import io
import sqlite3
import tarfile
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

from app import create_app
from app.backup import restore_backup
from app.db import get_db
from test_flask_site import ADMIN, PASSWORD, website, csrf, login, post, png


def admin_login(client):
    response = client.post('/admin/login', data={'admin_password': ADMIN, 'csrf_token': csrf(client, '/admin/login')})
    assert response.status_code == 302


def member_id(app, email='member@example.com'):
    with app.app_context():
        return get_db().execute('SELECT id FROM users WHERE email=?', (email,)).fetchone()[0]


def test_console_is_admin_only_and_absent_from_site_navigation(website):
    app, _, _ = website
    public, member = app.test_client(), app.test_client()
    login(member)
    for client in (public, member):
        for path in ('/admin', '/admin/users', '/admin/backups', '/admin/system', '/admin/security', '/admin/activity'):
            response = client.get(path)
            assert response.status_code == 302 and response.location.endswith('/admin/login'), path
        assert post(client, '/admin/backups/create', {'kind': 'full'}).status_code == 403
        assert post(client, '/admin/users', {'action': 'delete_account', 'user_id': member_id(app)}).status_code == 403
    administrator = app.test_client()
    admin_login(administrator)
    for path in ('/admin', '/admin/users', '/admin/backups', '/admin/system', '/admin/security', '/admin/activity'):
        response = administrator.get(path)
        assert response.status_code == 200, path
        assert response.headers['Cache-Control'] == 'private, no-store'
        soup = BeautifulSoup(response.data, 'html.parser')
        assert soup.select('nav.admin-tabs') and not soup.select('nav.nav')
        for form in soup.select('form[method="post"]'):
            assert form.find('input', attrs={'name': 'csrf_token'}), path
    for path in ('/', '/team', '/site-editor', '/outreach'):
        soup = BeautifulSoup(member.get(path).data, 'html.parser')
        assert not any(link.get('href', '').startswith('/admin') for link in soup.select('a[href]'))
    assert administrator.get('/admin-password-setter').location.endswith('/admin/users')
    assert b'password_hash' not in administrator.get('/admin/users').data


def test_manage_member_lifecycle_and_passwords(website):
    app, _, _ = website
    administrator = app.test_client()
    admin_login(administrator)
    assert post(administrator, '/admin/users', {'action': 'create_account', 'email': 'new@example.com', 'new_password': 'new-password-123'}).status_code == 302
    ident = member_id(app, 'new@example.com')
    account = app.test_client()
    assert post(account, '/login', {'email': 'new@example.com', 'password': 'new-password-123'}).status_code == 302
    assert post(administrator, '/admin/users', {'action': 'disable_account', 'user_id': ident}).status_code == 302
    assert account.get('/materials').status_code == 302
    assert post(account, '/login', {'email': 'new@example.com', 'password': 'new-password-123'}).status_code == 401
    assert post(administrator, '/admin/users', {'action': 'set_password', 'user_id': ident, 'new_password': 'reset-password-456'}).status_code == 302
    assert post(account, '/login', {'email': 'new@example.com', 'password': 'reset-password-456'}).status_code == 401
    assert post(administrator, '/admin/users', {'action': 'enable_account', 'user_id': ident}).status_code == 302
    assert post(account, '/login', {'email': 'new@example.com', 'password': 'reset-password-456'}).status_code == 302
    assert account.get('/materials').status_code == 200
    assert post(administrator, '/admin/users', {'action': 'change_email', 'user_id': ident, 'email': 'renamed@example.com'}).status_code == 302
    assert account.get('/materials').status_code == 302
    assert post(account, '/login', {'email': 'renamed@example.com', 'password': 'reset-password-456'}).status_code == 302
    assert post(administrator, '/admin/users', {'action': 'revoke_sessions', 'user_id': ident}).status_code == 302
    assert account.get('/materials').status_code == 302
    with app.app_context():
        get_db().execute("INSERT INTO whiteboards(user_id,objects) VALUES(?,'[]')", (ident,))
    assert post(administrator, '/admin/users', {'action': 'delete_account', 'user_id': ident}).status_code == 302
    with app.app_context():
        assert not get_db().execute('SELECT 1 FROM users WHERE id=?', (ident,)).fetchone()
        assert not get_db().execute('SELECT 1 FROM whiteboards WHERE user_id=?', (ident,)).fetchone()
        history = '\n'.join(str(tuple(row)) for row in get_db().execute('SELECT action,target,details FROM admin_events'))
        assert 'new-password-123' not in history and 'reset-password-456' not in history


def test_user_validation_and_csrf_preserve_accounts(website):
    app, _, _ = website
    administrator = app.test_client()
    admin_login(administrator)
    ident = member_id(app)
    assert administrator.post('/admin/users', data={'action': 'delete_account', 'user_id': ident}).status_code == 400
    assert post(administrator, '/admin/users', {'action': 'change_email', 'user_id': ident, 'email': 'second@example.com'}).status_code == 400
    assert post(administrator, '/admin/users', {'action': 'set_password', 'user_id': ident, 'new_password': 'short'}).status_code == 400
    assert post(administrator, '/admin/users', {'action': 'create_account', 'email': 'bad-address'}).status_code == 400
    with app.app_context():
        assert get_db().execute('SELECT COUNT(*) FROM users').fetchone()[0] == 2
        assert get_db().execute('SELECT email FROM users WHERE id=?', (ident,)).fetchone()[0] == 'member@example.com'


@pytest.mark.parametrize('kind', ['full', 'database'])
def test_admin_backup_create_download_and_restore(website, tmp_path, kind):
    app, _, _ = website
    administrator = app.test_client()
    admin_login(administrator)
    # This must snapshot committed data without nesting a SQLite write transaction.
    response = post(administrator, '/admin/backups/create', {'kind': kind})
    assert response.status_code == 302
    archives = list((app.config['DATA_DIR'] / 'backups').glob('surfbots-*'))
    assert len(archives) == 1
    name = archives[0].name
    response = administrator.get('/admin/backups/download/' + name)
    assert response.status_code == 200
    assert 'attachment;' in response.headers['Content-Disposition']
    assert response.headers['Cache-Control'] == 'private, no-store'
    download = tmp_path / name
    download.write_bytes(response.data)
    response.close()
    if kind == 'full':
        with tarfile.open(download) as archive:
            assert not any(name.startswith('data/backups/') for name in archive.getnames())
        restored = restore_backup(download, tmp_path / 'restored')
        restored_app = create_app({'TESTING': True, 'DATA_DIR': restored})
        assert restored_app.test_client().get('/blog').status_code == 200
    else:
        connection = sqlite3.connect(download)
        assert connection.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        assert connection.execute('SELECT COUNT(*) FROM users').fetchone()[0] == 2
        connection.close()
    for client in (app.test_client(),):
        assert client.get('/admin/backups/download/' + name).status_code == 302
        assert client.get('/data/backups/' + name).status_code == 404
    assert post(administrator, '/admin/backups/delete', {'name': name}).status_code == 302
    assert not archives[0].exists()
    assert administrator.get('/admin/backups/download/' + name).status_code == 404


def test_failed_backup_and_invalid_paths_are_safe(website, monkeypatch):
    app, _, _ = website
    administrator = app.test_client()
    admin_login(administrator)
    def fail(*args):
        raise OSError('simulated storage failure')
    monkeypatch.setattr('app.admin.create_backup', fail)
    assert post(administrator, '/admin/backups/create', {'kind': 'full'}).status_code == 503
    assert post(administrator, '/admin/backups/create', {'kind': 'invalid'}).status_code == 400
    assert post(administrator, '/admin/backups/delete', {'name': '../site.sqlite3'}).status_code == 404
    assert (app.config['DATA_DIR'] / 'site.sqlite3').is_file()
    assert not list(app.config['DATA_DIR'].glob('backups/.pending-*'))


def test_security_actions_revoke_sessions_and_change_admin_password(website):
    app, _, _ = website
    first, second = app.test_client(), app.test_client()
    member, another = app.test_client(), app.test_client()
    admin_login(first); admin_login(second)
    login(member); login(another, 'second@example.com')
    assert post(first, '/admin/security', {'action': 'revoke_all_sessions', 'current_password': 'wrong'}).status_code == 400
    assert member.get('/materials').status_code == 200
    assert post(first, '/admin/security', {'action': 'revoke_all_sessions', 'current_password': ADMIN}).status_code == 302
    assert member.get('/materials').status_code == 302 and another.get('/materials').status_code == 302
    fields = {'action': 'change_admin_password', 'current_password': ADMIN, 'new_password': 'updated-admin-password', 'confirm_password': 'updated-admin-password'}
    assert post(first, '/admin/security', fields).status_code == 302
    assert first.get('/admin').status_code == 200
    assert second.get('/admin').status_code == 302
    assert post(first, '/admin/logout').status_code == 302
    assert post(first, '/admin/login', {'admin_password': ADMIN}).status_code == 401
    assert post(first, '/admin/login', {'admin_password': 'updated-admin-password'}).status_code == 302


def test_system_checks_report_missing_and_changed_media(website):
    app, _, _ = website
    administrator = app.test_client()
    admin_login(administrator)
    response = post(administrator, '/admin/system', {'action': 'check', 'verify_media': '1'})
    assert response.status_code == 200 and b'All checks passed' in response.data
    with app.app_context():
        row = get_db().execute('SELECT path,name FROM assets LIMIT 1').fetchone()
        path = app.config['DATA_DIR'] / row['path']
    path.write_bytes(b'changed media contents')
    response = post(administrator, '/admin/system', {'action': 'check', 'verify_media': '1'})
    assert b'Some checks need attention' in response.data and b'Changed media files' in response.data
    path.unlink()
    response = post(administrator, '/admin/system', {'action': 'check'})
    assert b'Missing media files' in response.data
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM admin_events WHERE action='system_check'").fetchone()[0] == 3
