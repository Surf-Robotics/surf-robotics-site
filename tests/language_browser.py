"""Run with python tests/language_browser.py after installing Playwright Chromium."""
from pathlib import Path
import sys
import tempfile
import threading

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server, WSGIRequestHandler

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_flask_site import website


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def check(page):
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    page.route('**/*', lambda route: route.continue_() if route.request.url.startswith('http://127.0.0.1:')
               else route.abort())
    page.goto('/robot')
    versions = page.locator('.version-rail a').all_text_contents()
    page.locator('.language-switch [lang="zh-CN"]').click()
    expect(page.locator('.robot-Problem').first).to_have_text('问题：')
    expect(page.locator('.version-rail a')).to_have_text(versions)
    page.goto('/outreach')
    expect(page.locator('#cal-month-label')).to_have_text('2027年1月')
    page.locator('#cal-next').click()
    expect(page.locator('#cal-month-label')).to_have_text('2027年2月')
    page.locator('[data-event-id="workshop-print"]').click()
    expect(page.locator('#dialog-date')).to_have_text('2027年2月14日（计划中）')
    expect(page.locator('#dialog-title')).to_contain_text('3D 打印')
    page.locator('#dialog-close').click()
    page.locator('.language-switch [lang="en"]').click()
    expect(page.locator('#cal-month-label')).to_have_text('February 2027')
    expect(page.locator('#dialog-title')).to_contain_text('3D Printing')

    page.goto('/blog')
    page.locator('#blog-search').fill('Robot')
    page.locator('.language-switch [lang="zh-CN"]').click()
    expect(page.locator('#blog-search')).to_have_value('Robot')
    expect(page.locator('#blog-search')).to_have_attribute('placeholder', '搜索博文…')
    page.evaluate("""() => {
        document.querySelector('#blog-search').placeholder = 'Home';
        document.body.insertAdjacentHTML('beforeend',
            '<div class="blog-comment"><p>Home</p></div><div id="added">Read more</div>');
    }""")
    expect(page.locator('#blog-search')).to_have_attribute('placeholder', '首页')
    expect(page.locator('#added')).to_have_text('阅读全文')
    expect(page.locator('.blog-comment p').last).to_have_text('Home')
    page.locator('.language-switch [lang="en"]').click()
    expect(page.locator('#added')).to_have_text('Read more')
    expect(page.locator('#blog-search')).to_have_attribute('placeholder', 'Home')
    assert not errors, errors


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        app, _, _ = website.__wrapped__(Path(tmp))
        server = make_server('127.0.0.1', 0, app, threaded=True, request_handler=QuietHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch()
        try:
            for width in (375, 1366):
                check(browser.new_page(base_url=f'http://127.0.0.1:{server.server_port}',
                                       viewport={'width': width, 'height': 850}))
        finally:
            browser.close()
            server.shutdown()
