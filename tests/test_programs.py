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
