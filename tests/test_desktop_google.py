"""Verify Google browser handoff, proof possession, expiry and session isolation."""
import hashlib
import secrets

from bs4 import BeautifulSoup
import pytest

from app.db import get_db
from test_flask_site import website


def begin(site, remember=True):
    site.config['GOOGLE_CLIENT_ID'] = 'test-desktop-client'
    app = site.test_client()
    verifier = secrets.token_urlsafe(32)
    result = app.post('/auth/desktop/start', json={'challenge':hashlib.sha256(verifier.encode()).hexdigest(), 'remember_device':remember})
    assert result.status_code == 200
    return app, verifier, result.json


def google_approve(site, start, monkeypatch):
    browser = site.test_client()
    page = browser.get(start['authorize_path'])
    assert page.status_code == 200
    assert not BeautifulSoup(page.data, 'html.parser').select('nav.nav, input[name="password"]')
    nonce = browser.get_cookie('surf_google_nonce', path='/auth/google/callback').value
    monkeypatch.setattr('google.oauth2.id_token.verify_oauth2_token', lambda *_: {'email_verified':True, 'email':'second@example.com', 'nonce':nonce})
    browser.set_cookie('g_csrf_token', 'google-csrf')
    callback = browser.post('/auth/google/callback', data={'credential':'synthetic-google-credential', 'g_csrf_token':'google-csrf'})
    assert callback.status_code == 302
    assert callback.location == '/auth/desktop/approve/' + start['id']
    confirm = browser.get(callback.location)
    soup = BeautifulSoup(confirm.data, 'html.parser')
    assert 'second@example.com' in soup.get_text()
    token = soup.select_one('input[name="csrf_token"]')['value']
    approved = browser.post(callback.location, data={'csrf_token':token})
    assert approved.status_code == 200 and b'Return to Surf Chat' in approved.data
    return browser


def test_google_handoff_proof_one_use_and_separate_app_session(website, monkeypatch):
    site, _, _ = website
    app, verifier, start = begin(site)
    exchange = {'id':start['id'], 'verifier':verifier}
    assert app.post('/auth/desktop/exchange', json=exchange).status_code == 202
    assert app.post('/auth/desktop/exchange', json={**exchange,'verifier':secrets.token_urlsafe(32)}).status_code == 403
    assert app.get('/auth/desktop/approve/' + start['id']).status_code == 302
    browser = google_approve(site, start, monkeypatch)
    result = app.post('/auth/desktop/exchange', json=exchange)
    assert result.status_code == 200 and result.json['status'] == 'signed_in'
    assert result.headers['Cache-Control'] == 'private, no-store'
    with app.session_transaction() as native_session:
        assert native_session['auth_method'] == 'google' and native_session['remember_device']
        app_csrf = native_session['csrf']
    with browser.session_transaction() as browser_session:
        assert browser_session['csrf'] != app_csrf
    assert app.post('/auth/desktop/exchange', json=exchange).status_code == 409


def test_handoff_rejects_revoked_account_and_expired_requests(website, monkeypatch):
    site, _, _ = website
    app, verifier, start = begin(site)
    google_approve(site, start, monkeypatch)
    with site.app_context():
        get_db().execute('UPDATE users SET disabled=1 WHERE email=?', ('second@example.com',))
    assert app.post('/auth/desktop/exchange', json={'id':start['id'], 'verifier':verifier}).status_code == 403
    with site.app_context():
        get_db().execute('UPDATE desktop_signins SET expires_at=0 WHERE id=?', (start['id'],))
    assert app.post('/auth/desktop/exchange', json={'id':start['id'], 'verifier':verifier}).status_code == 410


def test_start_requires_valid_json_and_origin_and_approval_requires_google(website):
    site, _, _ = website
    app, _, start = begin(site)
    url = '/auth/desktop/start'
    assert app.post(url, json={'challenge':'bad'}).status_code == 400
    assert app.post(url, data={'challenge':'a'*64}).status_code == 400
    assert app.post(url, json={'challenge':'a'*64}, headers={'Origin':'https://unrelated.example'}).status_code == 403
    assert app.post('/auth/desktop/exchange', json={'id':'../invalid','verifier':'a'*43}).status_code == 400
    with site.app_context():
        member = get_db().execute('SELECT id,session_version FROM users LIMIT 1').fetchone()
    with app.session_transaction() as session:
        session.update(user_id=member['id'], user_version=member['session_version'], auth_method='password')
    assert app.get('/auth/desktop/approve/' + start['id']).status_code == 403


def test_native_login_uses_app_google_button_and_internal_password_form(website):
    site, _, _ = website
    site.config['GOOGLE_CLIENT_ID'] = 'test-client'
    client = site.test_client()
    client.set_cookie('surf_chat_desktop','1')
    page = BeautifulSoup(client.get('/team', headers={'User-Agent':'SurfChatDesktop/2.0.0'}).data, 'html.parser')
    assert page.select_one('#desktop-google-button')
    assert page.select_one('form[action="/login"] input[name="password"]')
    assert not page.select('script[src*="accounts.google.com"], #legacy-warning-box')
