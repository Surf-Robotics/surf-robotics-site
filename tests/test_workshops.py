import re
import time
from datetime import timedelta
from urllib.parse import urlsplit

import pytest
from bs4 import BeautifulSoup
from itsdangerous.timed import TimestampSigner

from app import auth, reminders, workshops
from app.db import get_db
from test_flask_site import website, csrf, login


def post(client, path, data):
    return client.post(path, data={**data, 'csrf_token': csrf(client, '/outreach')})


@pytest.fixture
def configured(website, monkeypatch):
    app, _, _ = website
    monkeypatch.setattr(reminders, 'mail_enabled', lambda: True)
    monkeypatch.setattr(workshops, 'today', lambda: '2026-12-21')
    app.config['SURF_PUBLIC_URL'] = 'https://example.org'
    return app


def signup(client, event='workshop-cad', email='parent@example.org', parent='Parent Example', children='A Child, B Child'):
    token = csrf(client, '/workshops/register')
    return client.post('/workshops/register', data={'csrf_token': token, 'event_id': event,
        'parent_name': parent, 'children_names': children, 'email': email})


def setup_password(client, password='a good long password'):
    token = csrf(client, '/workshops/password')
    return client.post('/workshops/password', data={'csrf_token': token, 'password': password, 'confirm_password': password})


def verification_path(app, recipient=None):
    with app.app_context():
        row = get_db().execute("SELECT body FROM workshop_mail WHERE subject LIKE 'Confirm%' AND (? IS NULL OR recipient=?) ORDER BY created_at DESC",
                               (recipient, recipient)).fetchone()
        text = reminders.cipher().decrypt(row['body']).decode()
    return urlsplit(re.search(r'https://[^\s]+/workshops/verify/[^\s]+', text).group()).path


def verify(client, path):
    token = csrf(client, path)
    return client.post(path, data={'csrf_token': token})


def test_registration_verify_login_and_isolation(configured):
    app = configured
    client = app.test_client()
    assert signup(client).status_code == 303
    mismatch = client.post('/workshops/password', data={'csrf_token':csrf(client, '/workshops/password'), 'password':'abcdefgh', 'confirm_password':'different'})
    assert mismatch.status_code == 400
    password_response = setup_password(client)
    assert password_response.status_code == 303
    instructions = client.get(password_response.location).get_data(as_text=True)
    assert 'Members Only' in instructions and 'email and password' in instructions
    assert 'email you when your workshop details change' in instructions
    path = verification_path(app)
    other = app.test_client()
    assert other.get(path).status_code == 400
    with app.app_context():
        assert get_db().execute('SELECT COUNT(*) FROM workshop_accounts').fetchone()[0] == 0
    assert client.get(path).status_code == 200
    assert verify(client, path).status_code == 303
    assert client.get(path).status_code == 400
    with app.app_context():
        row = get_db().execute('SELECT * FROM workshop_accounts').fetchone()
        assert row['password_hash'] != 'a good long password'
        assert get_db().execute('SELECT COUNT(*) FROM workshop_registrations').fetchone()[0] == 1
    assert post(client, '/login', {'email':'parent@example.org', 'password':'a good long password'}).status_code == 302
    page = client.get('/team', follow_redirects=True)
    assert b'Parent Example' in page.data and b'A Child, B Child' in page.data
    assert client.get('/team/outreach/workshops').status_code == 302
    assert client.get('/blog/edit').status_code == 302
    assert post(client, '/team/outreach/workshops/save', {'title':'No access'}).status_code == 302
    assert signup(client).status_code == 400  # Same family cannot register twice for one event.
    assert post(client, '/workshops/cancel', {'event_id':'workshop-cad'}).status_code == 303
    assert b'A Child, B Child' not in client.get('/workshops/account').data
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM workshop_mail WHERE event_id='workshop-cad' AND sent_at IS NULL").fetchone()[0] == 0


def test_pending_registration_session_lasts_24_hours_without_extending_member_sessions(configured, monkeypatch):
    client = configured.test_client()
    signup(client)
    assert setup_password(client).status_code == 303
    cookie = client.get_cookie(configured.config['SESSION_COOKIE_NAME'])
    assert cookie.expires is not None
    with client.session_transaction() as values:
        pending_values = dict(values)
    assert auth.session_lifetime(configured, pending_values) == timedelta(hours=24)
    assert auth.session_lifetime(configured, {**pending_values, 'user_id': 'member'}) == timedelta(hours=8)
    assert auth.session_lifetime(configured, {**pending_values, 'admin_version': 1}) == timedelta(hours=8)

    serializer = configured.session_interface.get_signing_serializer(configured)
    with monkeypatch.context() as old_cookie:
        old_cookie.setattr(TimestampSigner, 'get_timestamp', lambda self: int(time.time()) - 9 * 3600)
        signed = serializer.dumps(pending_values)
    client.set_cookie(configured.config['SESSION_COOKIE_NAME'], signed)
    assert client.get('/workshops/check-email').status_code == 200
    assert client.get(verification_path(configured)).status_code == 200


def test_reservations_remain_visible_if_a_family_member_joins_the_team(configured):
    client = configured.test_client()
    signup(client)
    setup_password(client)
    verify(client, verification_path(configured))
    with configured.app_context():
        get_db().execute('INSERT INTO users(id,email,email_hash,password_hash) VALUES(?,?,?,?)',
                         ('new-team-member', 'parent@example.org', workshops.email_hash('parent@example.org'),
                          auth.new_hash('team password')))
    post(client, '/login', {'email':'parent@example.org', 'password':'team password'})
    assert b'A Child, B Child' in client.get('/workshops/account').data
    assert signup(client).status_code == 400
    assert post(client, '/workshops/cancel', {'event_id':'workshop-cad'}).status_code == 303
    assert b'A Child, B Child' not in client.get('/workshops/account').data


def test_families_only_see_and_cancel_their_own_registrations(configured):
    first = configured.test_client()
    second = configured.test_client()
    signup(first, email='first@example.org', parent='First Parent', children='First Child')
    setup_password(first)
    verify(first, verification_path(configured, 'first@example.org'))
    signup(second, email='second-family@example.org', parent='Second Parent', children='Second Child')
    setup_password(second)
    verify(second, verification_path(configured, 'second-family@example.org'))

    assert post(first, '/login', {'email':'first@example.org', 'password':'wrong password'}).status_code == 401
    assert first.get('/workshops/account').status_code == 302
    assert post(first, '/login', {'email':'first@example.org', 'password':'a good long password'}).status_code == 302
    assert post(second, '/login', {'email':'second-family@example.org', 'password':'a good long password'}).status_code == 302
    assert b'First Child' in first.get('/workshops/account').data
    assert b'Second Child' not in first.get('/workshops/account').data
    assert b'First Child' not in second.get('/workshops/account').data
    assert post(first, '/workshops/cancel', {'event_id':'workshop-cad'}).status_code == 303
    assert b'Second Child' in second.get('/workshops/account').data


def test_event_changes_public_schedule_and_notifications(configured):
    app = configured
    participant = app.test_client()
    signup(participant)
    setup_password(participant)
    assert verify(participant, verification_path(app)).status_code == 303
    editor = app.test_client()
    login(editor)
    page = editor.get('/team/outreach/workshops')
    assert b'Parent Example' in page.data and b'A Child, B Child' in page.data
    update = dict(id='workshop-cad', title='Updated CAD', category='Design', event_date='2027-04-01',
                  event_time='10 AM Pacific', location='Library', level='Beginner', description='Build something',
                  update_note='Bring a laptop', status='active')
    assert post(editor, '/team/outreach/workshops/save', update).status_code == 303
    html = BeautifulSoup(editor.get('/outreach').data, 'html.parser')
    assert 'Updated CAD' in html.get_text()
    assert '2027-04-01' in html.get_text()
    with app.app_context():
        mail = get_db().execute("SELECT * FROM workshop_mail WHERE subject='Surf Robotics workshop update'").fetchall()
        assert len(mail) == 1 and mail[0]['recipient'] == 'parent@example.org'
        assert b'Bring a laptop' in reminders.cipher().decrypt(mail[0]['body'])
    assert post(editor, '/team/outreach/workshops/save', update).status_code == 303
    with app.app_context():
        assert get_db().execute("SELECT count(*) FROM workshop_mail WHERE subject='Surf Robotics workshop update'").fetchone()[0] == 1
    post(participant, '/login', {'email':'parent@example.org','password':'a good long password'})
    assert b'Bring a laptop' in participant.get('/workshops/account').data
    update['status'] = 'cancelled'
    post(editor, '/team/outreach/workshops/save', update)
    assert b'Updated CAD' not in editor.get('/outreach').data
    assert b'Cancelled' in participant.get('/workshops/account').data
    assert signup(app.test_client(), event='workshop-cad').status_code == 400


def test_signup_validation_and_existing_team_address(configured):
    client = configured.test_client()
    assert signup(client, event='missing').status_code == 400
    assert signup(client, email='bad-email').status_code == 400
    assert signup(client, email='attygt520@gmail.com').status_code == 400
    login(client)
    assert signup(client).status_code == 303
    with configured.app_context():
        assert get_db().execute("SELECT owner_type FROM workshop_registrations").fetchone()[0] == 'team'


def test_no_email_blocks_signup(website, monkeypatch):
    app, _, _ = website
    monkeypatch.setattr(reminders, 'mail_enabled', lambda: False)
    monkeypatch.setattr(workshops, 'today', lambda: '2026-12-21')
    client = app.test_client()
    assert signup(client).status_code == 503
    with app.app_context():
        assert get_db().execute('SELECT COUNT(*) FROM workshop_pending').fetchone()[0] == 0


def test_expired_verification(configured):
    client = configured.test_client()
    signup(client)
    setup_password(client)
    path = verification_path(configured)
    with configured.app_context():
        get_db().execute('UPDATE workshop_pending SET expires_at=?', (int(time.time())-1,))
    assert client.get(path).status_code == 400


def test_smtp_queue_retries_and_clears_secret(configured, monkeypatch):
    client = configured.test_client()
    signup(client)
    setup_password(client)
    sent = []
    class SMTP:
        def __init__(self, *args, **kwargs): pass
        def __enter__(self): return self
        def __exit__(self, *args): pass
        def login(self, *args): pass
        def send_message(self, message): sent.append(message)
    for key in reminders.SMTP_FIELDS:
        monkeypatch.setenv(key, 'example.org')
    monkeypatch.setattr(workshops.smtplib, 'SMTP_SSL', SMTP)
    workshops.process_mail(configured)
    assert len(sent) == 1 and '/workshops/verify/' in sent[0].get_content()
    with configured.app_context():
        row = get_db().execute('SELECT sent_at,body FROM workshop_mail').fetchone()
        assert row['sent_at'] and row['body'] == b''
    workshops.process_mail(configured)
    assert len(sent) == 1


def test_google_signin_requires_confirmed_address(configured, monkeypatch):
    app = configured
    app.config['GOOGLE_CLIENT_ID'] = 'test-client'
    client = app.test_client()
    signup(client)
    setup_password(client)
    def google_login(browser, email):
        browser.get('/team')
        nonce = browser.get_cookie('surf_google_nonce', path='/auth/google/callback').value
        monkeypatch.setattr('google.oauth2.id_token.verify_oauth2_token', lambda *_: {
            'email_verified': True, 'email':email, 'nonce':nonce})
        browser.set_cookie('g_csrf_token', 'google-csrf')
        return browser.post('/auth/google/callback', data={'credential':'token', 'g_csrf_token':'google-csrf'})
    assert google_login(client, 'parent@example.org').status_code == 403
    assert verify(client, verification_path(app)).status_code == 303
    assert google_login(client, 'parent@example.org').status_code == 302
    assert b'Parent Example' in client.get('/team', follow_redirects=True).data
    assert client.get('/team/outreach/workshops').status_code == 302
    with client.session_transaction() as participant_session:
        assert participant_session.get('workshop_user_id') and not participant_session.get('user_id')

    team_client = app.test_client()
    assert google_login(team_client, 'second@example.com').status_code == 302
    with team_client.session_transaction() as team_session:
        assert team_session.get('user_id') and not team_session.get('workshop_user_id')
    assert team_client.get('/team/outreach/workshops').status_code == 200


def test_mail_failure_retries(configured, monkeypatch):
    client = configured.test_client()
    signup(client)
    setup_password(client)
    for key in reminders.SMTP_FIELDS:
        monkeypatch.setenv(key, 'example.org')
    class FailingSMTP:
        def __init__(self, *args, **kwargs): raise OSError('unavailable')
    monkeypatch.setattr(workshops.smtplib, 'SMTP_SSL', FailingSMTP)
    workshops.process_mail(configured)
    with configured.app_context():
        row = get_db().execute('SELECT sent_at, attempts, body FROM workshop_mail').fetchone()
        assert row['sent_at'] is None and row['attempts'] == 1 and row['body']


def test_combined_service_starts_mail_worker(website, monkeypatch):
    import asyncio
    import threading
    from fastapi.testclient import TestClient
    from surf_chat import attach_chat, team
    app, _, _ = website
    app.testing = False
    started = {name: threading.Event() for name in ('team', 'reminders', 'workshops')}
    def fake_scheduler(name):
        async def run(*args):
            started[name].set()
            await asyncio.Event().wait()
        return run
    monkeypatch.setattr(team.TeamFeatures, 'scheduler', fake_scheduler('team'))
    monkeypatch.setattr(reminders, 'scheduler', fake_scheduler('reminders'))
    monkeypatch.setattr(workshops, 'scheduler', fake_scheduler('workshops'))
    with TestClient(attach_chat(app)) as client:
        assert client.get('/health').status_code == 200
        assert all(event.wait(2) for event in started.values())
