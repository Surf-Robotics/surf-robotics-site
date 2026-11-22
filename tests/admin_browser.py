"""Optional browser check: python tests/admin_browser.py. Uses synthetic data only."""
import json
import argparse
import sys
import tempfile
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from playwright.sync_api import sync_playwright
from werkzeug.serving import make_server, WSGIRequestHandler
from app import create_app, auth, store
from app.db import get_db


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--screenshots', type=Path)
    options = parser.parse_args()
    if options.screenshots:
        options.screenshots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='surf-admin-browser-') as temporary:
        directory = Path(temporary)
        app = create_app({'TESTING': True, 'DATA_DIR': directory / 'data'})
        password = 'browser-test-admin-123'
        with app.app_context():
            get_db().execute('INSERT INTO administrators(id,password_hash) VALUES(1,?)', (auth.new_hash(password),))
            store.save_accounts([{'id': 'browser-user', 'email': 'browser-member@example.com',
                                  'email_hash': __import__('hashlib').sha256(b'browser-member@example.com').hexdigest(),
                                  'password_hash': auth.new_hash('browser-member-123'), 'session_version': 0}])
        server = make_server('127.0.0.1', 0, app, threaded=True, request_handler=QuietHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{server.server_port}'
        report = {'pages_checked': 0, 'errors': [], 'overflow': []}
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                page = browser.new_page(viewport={'width': 1440, 'height': 1000})
                page.on('pageerror', lambda error: report['errors'].append(str(error)))
                page.goto(base + '/admin')
                assert page.url.endswith('/admin/login')
                page.get_by_label('Administrator password', exact=True).fill(password)
                page.get_by_role('button', name='Sign in', exact=True).click()
                page.wait_for_url(base + '/admin')
                for width in (1440, 390):
                    page.set_viewport_size({'width': width, 'height': 900})
                    for path in ('/admin', '/admin/users', '/admin/backups', '/admin/system', '/admin/security', '/admin/activity'):
                        response = page.goto(base + path)
                        assert response.status == 200, (width, path)
                        assert page.locator('nav.admin-tabs').is_visible()
                        assert page.locator('nav.nav').count() == 0
                        if page.evaluate('document.documentElement.scrollWidth > innerWidth + 2'):
                            report['overflow'].append([width, path])
                        if options.screenshots and path in ('/admin', '/admin/users', '/admin/backups'):
                            page.screenshot(path=str(options.screenshots / (str(width) + '-' + (path.split('/')[-1] or 'admin') + '.png')), full_page=False)
                        report['pages_checked'] += 1
                page.goto(base + '/admin/users')
                page.get_by_label('Search members').fill('missing')
                assert page.locator('#admin-user-empty').is_visible()
                page.get_by_label('Search members').fill('browser-member')
                assert not page.locator('#admin-user-empty').is_visible()
                page.locator('details.admin-user summary').click()
                assert page.get_by_role('button', name='Disable account', exact=True).is_visible()
                page.get_by_role('button', name='Disable account', exact=True).click()
                page.wait_for_url(base + '/admin/users')
                assert page.locator('.admin-badge').get_by_text('Disabled', exact=True).count() == 1
                page.goto(base + '/admin/backups')
                page.get_by_role('button', name='Create database snapshot', exact=True).click()
                page.wait_for_url(base + '/admin/backups')
                with page.expect_download() as event:
                    page.get_by_role('link', name='Download', exact=True).click()
                download = event.value
                download.save_as(directory / download.suggested_filename)
                assert (directory / download.suggested_filename).is_file()
                page.goto(base + '/admin/system')
                page.get_by_role('button', name='Run checks', exact=True).click()
                page.wait_for_url(base + '/admin/system')
                assert page.get_by_role('heading', name='All checks passed', exact=True).is_visible()
                report['user_controls'] = 'passed'
                report['backup_download'] = 'passed'
                report['system_checks'] = 'passed'
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        print(json.dumps(report, indent=2))
        assert not report['errors'], report['errors']
        assert not report['overflow'], report['overflow']


if __name__ == '__main__':
    main()
