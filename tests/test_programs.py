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
