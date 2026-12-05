"""Touch regression checks: python tests/terms_browser.py (synthetic data only)."""
import argparse
import json
from pathlib import Path
import sys
import tempfile
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server, WSGIRequestHandler
from test_flask_site import website, login


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--engine', choices=['chromium','webkit','all'], default='all')
    parser.add_argument('--webkit-executable', type=Path)
    parser.add_argument('--screenshots', type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    report = {'checks':0, 'engines':[], 'errors':[]}
    with tempfile.TemporaryDirectory(prefix='terms-browser-') as temporary:
        site, _, _ = website.__wrapped__(Path(temporary))
        client = site.test_client()
        login(client)
        cookie = client.get_cookie('surf_session').value
        server = make_server('127.0.0.1', 0, site, threaded=True, request_handler=QuietHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            with sync_playwright() as playwright:
                engines = ['chromium','webkit'] if args.engine == 'all' else [args.engine]
                for engine in engines:
                    launch = {'headless':True}
                    if engine == 'webkit' and args.webkit_executable:
                        launch['executable_path'] = str(args.webkit_executable.resolve())
                    browser = getattr(playwright, engine).launch(**launch)

                    def page_context(width=390, height=664, storage=None):
                        context = browser.new_context(viewport={'width':width,'height':height}, is_mobile=True, has_touch=True)
                        context.route('https://fonts.googleapis.com/**', lambda route: route.abort())
                        context.add_cookies([{'name':'surf_session','value':cookie,'url':base}])
                        if storage:
                            areas = ['sessionStorage','localStorage'] if storage == 'both' else ['sessionStorage']
                            context.add_init_script('for (const area of ' + json.dumps(areas) + ') Object.defineProperty(window, area, {get() {throw new DOMException("Storage unavailable", "SecurityError");}});')
                        page = context.new_page()
                        page.on('pageerror', lambda error: report['errors'].append(str(error)))
                        return context, page

                    def accept(page):
                        page.locator('[name="understood"]').tap()
                        page.get_by_role('button', name='Accept and continue', exact=True).tap()
                        expect(page.locator('[data-editor-terms]')).not_to_be_visible()
                        assert page.locator('[data-editor-terms]').evaluate('(dialog) => dialog.returnValue') == 'accepted'

                    for width,height in [(390,664),(360,640),(667,375),(568,320)]:
                        for route in ['/team','/site-editor','/blog/edit']:
                            context, page = page_context(width,height)
                            try:
                                page.goto(base + route)
                                dialog = page.locator('[data-editor-terms]')
                                expect(dialog).to_be_visible()
                                page.get_by_role('button', name='Accept and continue', exact=True).tap()
                                expect(dialog).to_be_visible()  # Required acknowledgement cannot be skipped.
                                assert page.locator('[name="understood"]').evaluate('(input) => input.validity.valueMissing')
                                page.keyboard.press('Escape')
                                expect(dialog).to_be_visible()
                                page.locator('.editor-terms-scroll').evaluate('(area) => area.scrollTop = area.scrollHeight')
                                if args.screenshots and route == '/site-editor' and width in (390,568):
                                    page.screenshot(path=str(args.screenshots/f'{engine}-{width}-terms.png'))
                                accept(page)
                                assert page.url == base + route  # No accidental GET/form navigation.
                                page.goto(base + '/outreach/edit')
                                expect(page.locator('[data-editor-terms]')).not_to_be_visible()
                                page.locator('#cmsForm input[name="title"]').fill('Mobile editor is usable')
                                report['checks'] += 1
                            finally:
                                context.close()

                    # Restored/auto-filled checkboxes need not fire a change event.
                    context, page = page_context()
                    page.goto(base + '/site-editor')
                    expect(page.locator('[data-editor-terms]')).to_be_visible()
                    page.locator('[name="understood"]').evaluate('(input) => input.checked = true')
                    page.get_by_role('button', name='Accept and continue', exact=True).tap()
                    expect(page.locator('[data-editor-terms]')).not_to_be_visible()
                    context.close(); report['checks'] += 1

                    # Both storage APIs denied: still accept and release modal/inert state.
                    context, page = page_context(storage='both')
                    page.goto(base + '/outreach/edit')
                    accept(page)
                    page.locator('#cmsForm input[name="title"]').fill('Storage is optional')
                    context.close(); report['checks'] += 1

                    # A session-storage failure must not prevent the 30-day option.
                    for storage in [None, 'session']:
                        context, page = page_context(storage=storage)
                        page.goto(base + '/site-editor')
                        page.locator('[name="suppress"]').tap()
                        accept(page)
                        until = page.evaluate('Number(localStorage.getItem(`surf-editor-terms-until:${document.querySelector("[data-editor-terms]").dataset.userId}`))')
                        assert time.time()*1000 < until <= time.time()*1000 + 30*86400*1000
                        page.reload()
                        expect(page.locator('[data-editor-terms]')).not_to_be_visible()
                        context.close(); report['checks'] += 1

                    context, page = page_context(360,640)
                    page.goto(base + '/whiteboard')
                    accept(page)
                    context.close(); report['checks'] += 1

                    context, page = page_context()
                    page.goto(base + '/site-editor')
                    page.locator('[name="understood"]').check()
                    page.get_by_role('button', name='Accept and continue', exact=True).focus()
                    page.keyboard.press('Enter')
                    expect(page.locator('[data-editor-terms]')).not_to_be_visible()
                    context.close(); report['checks'] += 1
                    browser.close()
                    report['engines'].append(engine)
                    print(f'{engine}: passed touch, validation, restored checkbox, storage, short-screen, and keyboard checks', flush=True)
        finally:
            server.shutdown()
    assert not report['errors'], report['errors']
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
