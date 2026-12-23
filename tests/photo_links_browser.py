"""Check that gallery photos are not interactive and filtering still works."""
from pathlib import Path
import sys
import tempfile
import threading

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server, WSGIRequestHandler

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from app import store
from app.db import get_db
from test_flask_site import login, png, post, website


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def main():
    with tempfile.TemporaryDirectory(prefix='photo-links-browser-') as temporary:
        app, _, _ = website.__wrapped__(Path(temporary))
        editor = app.test_client()
        login(editor)
        for name in ('first.png', 'later.png'):
            assert post(editor, '/media-library', {'media': (png(), name)},
                        content_type='multipart/form-data').status_code == 302
        with app.app_context():
            robots = store.records('robots')
            for robot in robots:
                robot['media'] = []
            for robot, name in zip(robots, ('first.png', 'later.png')):
                asset_id = get_db().execute('SELECT id FROM assets WHERE name=?', (name,)).fetchone()[0]
                robot['media'] = [{'name': name, 'type': 'image/png', 'url': '/media/' + asset_id}]
            store.save_records('robots', robots)
        server = make_server('127.0.0.1', 0, app, threaded=True, request_handler=QuietHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                for width in (1200, 375):
                    page = browser.new_page(viewport={'width': width, 'height': 850})
                    page.route('https://fonts.googleapis.com/**', lambda route: route.abort())
                    errors = []
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    page.goto(base + '/live-media')
                    photos = page.locator('#gallery .gallery-photo')
                    expect(photos).to_have_count(2)
                    expect(page.locator('#gallery-filters')).to_be_visible()
                    assert photos.locator('a').count() == 0
                    original_url = page.url
                    photos.first.locator('img').click()
                    assert page.url == original_url
                    assert page.locator('.photo-dialog').count() == 0
                    page.locator('#gallery-filters button[data-category]').nth(1).click()
                    expect(page.locator('#gallery .gallery-photo:visible')).to_have_count(1)
                    page.locator('#gallery-filters button[data-category=""]').click()
                    expect(page.locator('#gallery .gallery-photo:visible')).to_have_count(2)
                    assert not errors, errors
                    page.close()
                browser.close()
        finally:
            server.shutdown()


if __name__ == '__main__':
    main()
