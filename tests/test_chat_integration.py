"""Exercise chat against the real website factory with temporary member data."""
import re

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from app.db import get_db
from surf_chat import attach_chat
from test_flask_site import PASSWORD, website


def sign_in(client, email):
    client.headers.pop('X-CSRF-Token', None)
    page = client.get('/team')
    token = BeautifulSoup(page.text, 'html.parser').select_one('meta[name="csrf-token"]')['content']
    response = client.post('/login', data={'email': email, 'password': PASSWORD, 'csrf_token': token})
    assert response.status_code == 200, response.text[:300]
    identity = client.get('/chat/api/me')
    assert identity.status_code == 200, identity.text
    client.headers['X-CSRF-Token'] = identity.json()['csrf_token']
    user = identity.json()['user']
    updated = client.patch('/chat/api/me/profile', json={'username': 'Builder One' if email == 'attygt520@gmail.com' else 'Builder Two', 'user_id': user['user_id']})
    assert updated.status_code == 200, updated.text
    return updated.json()['user']


def test_real_site_login_chat_messages_files_and_logout(website):
    site, _, _ = website
    application = attach_chat(site)
    alice = TestClient(application, base_url='https://www.surfbots.org')
    bob = TestClient(application, base_url='https://www.surfbots.org')
    visitor = TestClient(application, base_url='https://www.surfbots.org')
    assert visitor.get('/').status_code == 200
    assert visitor.get('/health').status_code == 200
    assert visitor.get('/chat/healthz').json() == {'status': 'ok'}
    assert visitor.get('/chat/api/me').status_code == 401
    page = visitor.get('/chat/')
    assert page.status_code == 200
    for asset in set(re.findall(r'(?:href|src)="(/chat/static/[^"#]+)"', page.text)):
        assert visitor.get(asset).status_code == 200, asset
    alice.get('/chat/login')
    first = sign_in(alice, 'attygt520@gmail.com')
    second = sign_in(bob, 'second@example.com')
    group = alice.post('/chat/api/groups', json={'name': 'Robot build', 'invite_ids': [second['user_id']]})
    assert group.status_code == 200, group.text
    cid = group.json()['conversation']['id']
    with bob.websocket_connect('wss://www.surfbots.org/chat/ws') as socket:
        sent = alice.post(f'/chat/api/conversations/{cid}/messages', data={'body': 'Build notes'}, files={'file': ('notes.txt', b'synthetic robot notes')})
        assert sent.status_code == 200, sent.text
        assert socket.receive_json()['message']['body'] == 'Build notes'
        attachment = sent.json()['message']['attachment']['url']
        assert bob.get(attachment).content == b'synthetic robot notes'
        assert visitor.get(attachment).status_code == 401
    with alice.websocket_connect('wss://www.surfbots.org/chat/ws') as socket:
        assert alice.post('/logout', data={'csrf_token': alice.headers['X-CSRF-Token']}).status_code == 200
        assert alice.get('/chat/api/me').status_code == 401
        socket.send_text('ping')
        with pytest.raises(WebSocketDisconnect):
            socket.receive_text()
    assert sign_in(alice, 'attygt520@gmail.com')['id'] == first['id']
    with site.app_context():
        get_db().execute('UPDATE users SET disabled=1 WHERE email=?', ('second@example.com',))
    assert bob.get('/chat/api/me').status_code == 401


def test_real_site_google_session_csrf_and_revocation(website):
    site, _, _ = website
    application = attach_chat(site)
    client = TestClient(application, base_url='https://www.surfbots.org')
    with site.app_context():
        row = get_db().execute('SELECT id,session_version FROM users WHERE email=?', ('second@example.com',)).fetchone()
        ident, version = row['id'], row['session_version']
        get_db().execute('UPDATE users SET password_hash=NULL WHERE id=?', (ident,))
    signer = site.session_interface.get_signing_serializer(site)
    cookie = signer.dumps({'user_id': ident, 'user_version': version, 'auth_method': 'google', '_permanent': True})
    client.cookies.set(site.config['SESSION_COOKIE_NAME'], cookie, domain='www.surfbots.org', path='/')
    identity = client.get('/chat/api/me')
    assert identity.status_code == 200
    assert client.post('/chat/api/groups', json={'name': 'No CSRF'}).status_code == 403
    client.headers['X-CSRF-Token'] = identity.json()['csrf_token']
    assert client.post('/chat/api/groups', json={'name': 'Valid session'}).status_code == 200
    with site.app_context():
        get_db().execute('UPDATE users SET session_version=? WHERE id=?', (str(int(version)+1), ident))
    assert client.get('/chat/api/me').status_code == 401


def test_real_site_shared_navigation_team_channels_threads_and_scheduler(website):
    import asyncio
    import sqlite3
    import time
    site, _, _ = website
    application = attach_chat(site)
    alice = TestClient(application, base_url='https://www.surfbots.org')
    bob = TestClient(application, base_url='https://www.surfbots.org')
    sign_in(alice, 'attygt520@gmail.com')
    sign_in(bob, 'second@example.com')
    chat = BeautifulSoup(alice.get('/chat/').text, 'html.parser')
    home = BeautifulSoup(alice.get('/').text, 'html.parser')
    assert len(chat.select('nav.nav')) == 1 and len(chat.select('.nav-logo')) == 1
    assert chat.select_one('.nav-logo').get_text(strip=True) == home.select_one('.nav-logo').get_text(strip=True)
    assert not chat.select('.chat-brand')
    assert not chat.select('.nav-links a[href="/chat/"], .footer-nav a[href="/chat/"]')
    assert chat.select_one('.nav-links a[href="/team"][aria-current="page"]')
    menu = BeautifulSoup(alice.get('/team').text, 'html.parser')
    link = menu.select_one('main section a[href="/chat/"]')
    assert link and link.get_text(strip=True) == 'Open team chat'
    assert menu.select_one('main section a[href="/surf-chat"]')
    assert link.find_parent('section').select_one('h2').get_text(strip=True) == 'Team chat'
    assert menu.select_one('a[href="/blog/edit"]')
    assert not menu.select('.nav-links a[href="/chat/"]')
    assert alice.get(link['href']).status_code == 200
    visitor = TestClient(application, base_url='https://www.surfbots.org')
    assert not BeautifulSoup(visitor.get('/team').text, 'html.parser').select('a[href="/chat/"]')
    assert visitor.get('/chat/api/conversations').status_code == 401
    assert [(a['href'],a.get_text(strip=True)) for a in home.select('.nav-links a')] == [(a['href'],a.get_text(strip=True)) for a in chat.select('.nav-links a')]
    assert chat.select_one('link[href="/static/style.css"]')
    assert chat.select_one('script[src="/static/main.js"]')
    assert not chat.select('script[src*="site-shell.js"]')
    defaults = alice.get('/chat/api/conversations').json()['conversations']
    assert {c['name'] for c in defaults} == {'general','hardware','software','outreach'}
    assert all(c['is_public'] and len(c['members']) == 2 for c in defaults)
    cid = next(c['id'] for c in defaults if c['name'] == 'software')
    root = alice.post(f'/chat/api/conversations/{cid}/messages', data={'body':'Code review','rich_body':'<p><strong>Code review</strong></p>'}).json()['message']
    reply = bob.post(f'/chat/api/conversations/{cid}/messages', data={'body':'Looks good','thread_root_id':root['id']})
    assert reply.status_code == 200, reply.text
    assert reply.json()['thread']['reply_count'] == 1
    assert len(alice.get(f'/chat/api/conversations/{cid}/messages').json()['messages']) == 1
    assert len(alice.get(f'/chat/api/conversations/{cid}/threads/{root["id"]}').json()['messages']) == 1
    queued = alice.post(f'/chat/api/conversations/{cid}/messages',data={'body':'Tomorrow progress','scheduled_at':int(time.time())+3600})
    assert queued.status_code == 200, queued.text
    with sqlite3.connect(application.state.db_path) as db:
        db.execute("UPDATE scheduled_messages SET scheduled_at=? WHERE status='queued'", (int(time.time())-1,))
    assert asyncio.run(application.state.dispatch_due()) == 1
    assert asyncio.run(application.state.dispatch_due()) == 0
    assert alice.get('/chat/api/scheduled').json()['scheduled'][0]['status'] == 'sent'
