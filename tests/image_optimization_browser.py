"""Verify a published photo's optimized response in desktop and mobile browsers."""
from pathlib import Path
import sys
import tempfile
import threading

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import WSGIRequestHandler, make_server

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from app.image_optimization import MAX_PHOTO_BYTES, MAX_PHOTO_SIDE
from test_flask_site import login, website
from test_image_optimization import asset_for, noisy_photo, publish_photo


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def main():
    with tempfile.TemporaryDirectory(prefix='photo-size-browser-') as temporary:
        app, _, _ = website.__wrapped__(Path(temporary))
        editor = app.test_client()
        login(editor)
        original = noisy_photo()
        publish_photo(editor, original, 'event.jpg')
        asset_url = '/media/' + asset_for(app, 'event.jpg')['id']
        server = make_server('127.0.0.1', 0, app, threaded=True, request_handler=QuietHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                for width in (1200, 375):
                    page = browser.new_page(viewport={'width': width, 'height': 850})
                    page.route('https://fonts.googleapis.com/**', lambda route: route.abort())
                    errors, photos = [], []
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    page.on('response', lambda response: photos.append(response) if response.url == base + asset_url else None)
                    page.goto(base + '/blog')
                    image = page.locator('.blog-card', has=page.get_by_role('heading', name='A community visit')).locator('img.blog-media')
                    image.scroll_into_view_if_needed()
                    expect(image).to_have_js_property('complete', True)
                    assert 0 < image.evaluate('(element) => element.naturalWidth') <= MAX_PHOTO_SIDE
                    assert 0 < image.evaluate('(element) => element.naturalHeight') <= MAX_PHOTO_SIDE
                    assert image.locator('xpath=ancestor::a').count() == 0
                    assert photos and len(photos[0].body()) <= MAX_PHOTO_BYTES < len(original)
                    assert photos[0].headers['content-type'].startswith('image/jpeg')
                    assert not errors, errors
                    page.close()
                browser.close()
        finally:
            server.shutdown()


if __name__ == '__main__':
    main()
