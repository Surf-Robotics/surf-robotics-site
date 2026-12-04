"""Desktop presentation, login return, and persistent session contracts."""
import time

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
from itsdangerous import TimestampSigner
import pytest

from app.db import get_db
from desktop.surf_chat import launch_command, site_origin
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
    assert login.select_one('.page-hero-title').get_text() == 'Surf Chat'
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


def test_launcher_origin_and_isolated_profile():
    command = launch_command('https://www.surfbots.org')
    assert '--app=https://www.surfbots.org/chat/?desktop=1' in command
    profile = next(arg for arg in command if arg.startswith('--user-data-dir='))
    assert 'Surf Chat' in profile
    assert profile not in launch_command('http://localhost:8000')
    for invalid in ('javascript:alert(1)', 'http://example.com', 'https://user:password@example.com', 'https://example.com/chat/'):
        with pytest.raises(ValueError):
            site_origin(invalid)
