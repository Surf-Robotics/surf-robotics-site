"""Desktop presentation, login return, and persistent session contracts."""
import time

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner
import pytest

from app.db import get_db
from surf_chat import attach_chat
from test_flask_site import PASSWORD, website


def test_desktop_signin_returns_to_chat_without_website_navigation(website):
    site, _, _ = website
    client = TestClient(attach_chat(site), base_url='https://www.surfbots.org')
    normal = BeautifulSoup(client.get('/chat/').text, 'html.parser')
    assert normal.select_one('nav.nav')
    page = BeautifulSoup(client.get('/chat/?desktop=1').text, 'html.parser')
    assert page.title.string == 'Surf Chat'
    assert not page.select('nav.nav, footer.footer, .member-home-link')
    assert page.select_one('#app-shell') and page.select_one('#site-signin-link')
    assert client.cookies.get('surf_chat_desktop') == '1'
    for element in page.select('link[href^="/chat/"], script[src^="/chat/"]'):
        assert client.get(element.get('href') or element['src']).status_code == 200
    manifest = client.get('/chat/manifest.webmanifest').json()
    assert manifest['name'] == 'Surf Chat' and manifest['display'] == 'standalone'
    login = BeautifulSoup(client.get('/chat/login').text, 'html.parser')
    assert not login.select('nav.nav, footer.footer')
    assert not login.select('.page-hero')
    assert login.title.string.startswith('Surf Chat')
    token = login.select_one('meta[name="csrf-token"]')['content']
    signed_in = client.post('/login', data={'email':'attygt520@gmail.com', 'password':PASSWORD,
                                          'csrf_token':token, 'remember_device':'on'})
    assert signed_in.url.path == '/chat/' and str(signed_in.url).endswith('desktop=1')
    assert client.get('/chat/api/me').status_code == 200
    assert not BeautifulSoup(client.get('/chat/').text, 'html.parser').select('nav.nav')
    assert client.get('/team').url.path == '/chat/'


@pytest.mark.parametrize(('remember', 'age_hours', 'expected'), [(True, 9, 200), (False, 9, 401), (True, 14*24+1, 401)])
def test_desktop_session_age_is_enforced_for_chat(website, monkeypatch, remember, age_hours, expected):
    site, _, _ = website
    client = TestClient(attach_chat(site), base_url='https://www.surfbots.org')
    with site.app_context():
        member = get_db().execute('SELECT id,session_version FROM users LIMIT 1').fetchone()
    serializer = site.session_interface.get_signing_serializer(site)
    with monkeypatch.context() as patch:
        timestamp = int(time.time()) - age_hours * 3600
        patch.setattr(TimestampSigner, 'get_timestamp', lambda self: timestamp)
        cookie = serializer.dumps({'user_id':member['id'], 'user_version':member['session_version'],
                                   '_permanent':True, 'remember_device':remember})
    client.cookies.set('surf_session', cookie, domain='www.surfbots.org', path='/')
    assert client.get('/chat/api/me').status_code == expected
