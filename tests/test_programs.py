import json

from bs4 import BeautifulSoup

from app.db import get_db

from app import store
from test_flask_site import website


def test_program_pages(website):
    app, _, _ = website
    client = app.test_client()
    navigation = [
        dict(label='Live & Media', url='/outreach#:~:text=Meet'),
        dict(label='Sponsors', url='/outreach'),
        dict(label='Partner', url='/outreach#partner'),
    ]
    with app.app_context():
        store.set_setting('navigation', navigation)
    for path in ['/live-media', '/sponsors']:
        response = client.get(path)
        assert response.status_code == 200
        page = BeautifulSoup(response.data, 'html.parser')
        assert page.select_one('#navLinks .active')['href'] == path
        assert page.select_one('#navLinks a[href="/outreach#partner"]')
        if path == '/live-media':
            assert len(page.select('video[controls]')) == 2
            assert page.select_one('script[src="/static/notifications.js"]')
        else:
            assert page.select_one('a[href="/outreach/reach-out"]')
            assert page.select_one('a[href^="https://hcb.hackclub.com/"]')
    with app.app_context():
        assert store.setting('navigation') == navigation


def test_home_events_and_missing_page(website):
    app, _, _ = website
    client = app.test_client()
    home = BeautifulSoup(client.get('/').data, 'html.parser')
    assert home.select_one('main .upcoming a[href="/live-media#streams"]')
    assert home.select_one('.upcoming [data-notify="workshops"]')
    missing = client.get('/missing-page')
    assert missing.status_code == 404
    page = BeautifulSoup(missing.data, 'html.parser')
    assert [a['href'] for a in page.select('main a')] == ['/', '/outreach#workshops', '/live-media']
    assert client.get('/api/missing-page').is_json


def test_outreach_programs_replace_combined_page_without_overwriting_it(website):
    app, _, _ = website
    legacy = dict(title='Outreach & Sponsors', blocks=[dict(title='Live & Media', body='Old copy')])
    with app.app_context():
        store.save_page('outreach', legacy)
        store.set_setting('outreach_cms_published', True)
    client = app.test_client()
    for path in ('/outreach', '/outreach.html'):
        page = BeautifulSoup(client.get(path).data, 'html.parser')
        assert page.h1.get_text(strip=True) == 'Outreach'
        assert 'Old copy' not in page.text
        links = page.select('#surf-directory a')
        assert len(links) == 7
        for link in links:
            targets = page.select(link['href'])
            assert len(targets) == 1
            assert targets[0].h2.get_text(strip=True) == link.text
        assert len(page.select('#workshops .value-item')) == 3
        assert len(page.select('#impact dt')) == 3
        assert len(page.select('#notify [data-notify]')) == 3
        for form in ('join', 'request-address', 'reach-out'):
            assert page.select_one(f'a[href="/outreach/{form}"]')
        assert client.get(page.select_one('#resources a[download]')['href']).status_code == 200
    with app.app_context():
        assert store.page('outreach') == legacy


def test_outreach_layout_preview_and_publish(website):
    from test_flask_site import login, post

    app, _, _ = website
    editor = app.test_client()
    login(editor)
    visitor = app.test_client()
    fields = dict(title='Outreach & Sponsors', layout='custom', intent='draft')
    assert post(editor, '/pages/outreach/edit', fields).status_code == 302
    assert b'surf-directory' not in editor.get('/preview/outreach').data
    assert b'surf-directory' in visitor.get('/outreach').data
    fields['intent'] = 'publish'
    assert post(editor, '/pages/outreach/edit', fields).status_code == 302
    assert b'surf-directory' not in visitor.get('/outreach').data
    fields['layout'] = 'programs'
    assert post(editor, '/pages/outreach/edit', fields).status_code == 302
    assert b'surf-directory' in visitor.get('/outreach').data


def test_viewer_registration_is_separate_from_member_access(website, monkeypatch):
    from google.oauth2 import id_token
    app, _, _ = website
    app.config['GOOGLE_CLIENT_ID'] = 'viewer-test'
    client = app.test_client()
    watch = b'@FTCTeamSurf/live"'
    assert watch not in client.get('/live-media').data
    def register():
        page = BeautifulSoup(client.get('/live-media/register').data, 'html.parser')
        assert page.select_one('.viewer-card #viewer-google')
        assert page.select_one('.viewer-date time')['datetime']
        assert page.select_one('a[href="/live-media#streams"]')
        assert not page.select_one('input[type=password]')
        with client.session_transaction() as state:
            claims['nonce'] = state['viewer_nonce']
        return dict(credential='sample', csrf_token=page.select_one('form input[name=csrf_token]')['value'])

    claims = dict(sub='viewer', email='viewer@example.org', email_verified=True)
    def verify(token, transport, audience):
        assert token == 'sample' and audience == 'viewer-test'
        return claims
    monkeypatch.setattr(id_token, 'verify_oauth2_token', verify)
    assert client.post('/live-media/register', data={'credential':'sample'}).status_code == 400
    form = register()
    claims['nonce'] = 'different'
    assert client.post('/live-media/register', data=form).status_code == 403
    claims['email_verified'] = False
    assert client.post('/live-media/register', data=register()).status_code == 403
    claims['email_verified'] = True
    form = register()
    response = client.post('/live-media/register', data=form)
    assert response.status_code == 303 and response.location == '/live-media#streams'
    assert client.post('/live-media/register', data=form).status_code == 400
    page = client.get('/live-media')
    assert watch in page.data and page.cache_control.no_store
    assert watch not in app.test_client().get('/live-media').data
    with client.session_transaction() as state:
        assert 'user_id' not in state and 'admin_version' not in state
        assert 'viewer@example.org' not in str(state)
    assert client.post('/live-media/sign-out', data=form).status_code == 303
    assert watch not in client.get('/live-media').data


def test_bilingual_navigation_and_watch_label(website):
    app, _, _ = website
    client = app.test_client()
    page = BeautifulSoup(client.get('/live-media').data, 'html.parser')
    assert [button.text for button in page.select('.language-switch button')] == ['EN', '中文']
    link = page.select_one('#streams a[href="/live-media/register"]')
    assert link.text == 'Register to watch'
    labels = client.get('/static/zh-CN.json').get_json()
    assert labels[link.text] == '报名观看'
    assert labels['Outreach'] == '社区活动'
    assert labels['Upcoming Livestreams'] == '近期直播'


def test_navigation_order_preserves_cms_customization(website):
    from app.content import DEFAULT_NAV, site_navigation
    app, _, _ = website
    expected = ['/', '/about', '/season', '/robot', '/live-media', '/blog', '/outreach', '/sponsors', '/team']
    old = [DEFAULT_NAV[i] for i in (0, 1, 2, 3, 6, 4, 7, 5, 8)]
    with app.app_context():
        store.set_setting('navigation', old)
    page = BeautifulSoup(app.test_client().get('/').data, 'html.parser')
    for selector in ['#navLinks a', '.footer-nav a']:
        assert [link['href'] for link in page.select(selector)] == expected
    with app.app_context():
        assert store.setting('navigation') == old
        store.set_setting('navigation_order_saved', True)
        assert site_navigation() == old


def test_home_updates_show_latest_published_posts(website):
    app, _, _ = website
    with app.app_context():
        db = get_db()
        db.execute('DELETE FROM posts')
        for position, (ident, status, date) in enumerate([
            ('old', 'published', '2025-01-01'), ('new', 'published', '2026-04-01'),
            ('draft', 'draft', '2027-01-01'), ('middle', 'published', '2026-02-01'),
            ('other', 'published', '2026-01-01'),
        ]):
            payload = dict(id=ident, title=ident, date=date, category='Team', excerpt='Update')
            db.execute('INSERT INTO posts(id,title,date,category,status,position,payload) VALUES(?,?,?,?,?,?,?)',
                       (ident, ident, date, 'Team', status, position, json.dumps(payload)))
        db.commit()
    page = BeautifulSoup(app.test_client().get('/').data, 'html.parser')
    cards = page.select('.home-update-card')
    assert [card.h3.get_text() for card in cards] == ['new', 'middle', 'other']
    assert cards[0].select_one('a')['href'] == '/blog#post-new'
    assert not page.select_one('#kickoffVideo')
    with app.app_context():
        db = get_db()
        db.execute('DELETE FROM posts')
        db.commit()
    assert b'No posts yet' in app.test_client().get('/').data
