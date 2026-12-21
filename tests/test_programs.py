from bs4 import BeautifulSoup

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
