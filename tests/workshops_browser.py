"""Exercise workshop registration calendars with synthetic data."""
from pathlib import Path
import re
import sys
import tempfile
import threading
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from playwright.sync_api import sync_playwright, expect
from werkzeug.serving import make_server, WSGIRequestHandler
from app import reminders, workshops
from app.db import get_db
from test_flask_site import website


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def main():
    with tempfile.TemporaryDirectory(prefix='workshop-browser-') as temporary:
        site, _, _ = website.__wrapped__(Path(temporary))
        workshops.today = lambda: '2026-12-21'
        reminders.mail_enabled = lambda: True
        with site.app_context():
            get_db().execute("""INSERT INTO workshop_events(id,title,category,event_date)
                VALUES('second-cad','Another CAD workshop','Design','2027-01-24')""")
        server = make_server('127.0.0.1', 0, site, threaded=True, request_handler=QuietHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                for width in (1100, 375):
                    page = browser.new_page(viewport={'width':width, 'height':850})
                    page.route('https://fonts.googleapis.com/**', lambda route: route.abort())
                    errors = []
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    page.goto(base + '/outreach')
                    page.locator('[data-event-id="workshop-cad"]').click()
                    expect(page.locator('#dialog-reserve-btn')).to_have_attribute('href', '/workshops/register?event=workshop-cad')
                    calendar_style = page.locator('#cal-month-label').evaluate("el => {let s=getComputedStyle(el); return [s.fontSize,s.marginTop,s.marginBottom]}")
                    page.locator('#dialog-reserve-btn').click()
                    assert page.locator('#signup-cal-month').evaluate("el => {let s=getComputedStyle(el); return [s.fontSize,s.marginTop,s.marginBottom]}") == calendar_style
                    expect(page.locator('#workshop-event')).to_have_value('workshop-cad')
                    page.wait_for_function("document.querySelectorAll('#signup-cal-days button:disabled').length > 0")
                    expect(page.locator('#signup-cal-days .is-selected')).to_have_text('24')
                    page.locator('#signup-cal-days .has-event').click()
                    expect(page.locator('#workshop-event')).to_have_value('')
                    expect(page.locator('#signup-cal-days .is-selected')).to_be_focused()
                    page.locator('#workshop-event').select_option('second-cad')
                    expect(page.locator('#signup-cal-days .is-selected')).to_have_text('24')
                    page.locator('#signup-cal-next').click()
                    page.locator('#signup-cal-days .has-event').click()
                    expect(page.locator('#workshop-event')).to_have_value('workshop-print')
                    page.locator('#workshop-event').select_option('workshop-cad')
                    expect(page.locator('#signup-cal-days .is-selected')).to_have_text('24')
                    page.locator('#workshop-event').select_option('workshop-print')
                    page.wait_for_function("document.querySelector('link[href=\"/static/public.css\"]')?.sheet")
                    button_style = page.get_by_role('button', name='Continue', exact=True).evaluate("el => {let s=getComputedStyle(el); return [s.fontFamily,s.textTransform,s.borderRadius]}")
                    assert 'DM Sans' in button_style[0] and button_style[1:] == ['none', '10px']
                    page.locator('[name=parent_name]').fill('Example Parent')
                    page.locator('[name=children_names]').fill('Example Child')
                    email = f'parent-{width}@example.org'
                    page.locator('[name=email]').fill(email)
                    page.get_by_role('button', name='Continue', exact=True).click()
                    expect(page).to_have_url(base + '/workshops/password')
                    assert page.locator('input[type=email]').count() == 0
                    page.locator('[name=password]').fill('a good long password')
                    page.locator('[name=confirm_password]').fill('a good long password')
                    page.get_by_role('button', name='Continue', exact=True).click()
                    expect(page.get_by_role('heading', name='Check your email')).to_be_visible()
                    expect(page.get_by_text('After confirming, you can sign in', exact=False)).to_be_visible()
                    with site.app_context():
                        row = get_db().execute("SELECT body FROM workshop_mail WHERE recipient=? AND subject LIKE 'Confirm%'", (email,)).fetchone()
                        message = reminders.cipher().decrypt(row['body']).decode()
                    path = urlsplit(re.search(r'https://[^\s]+/workshops/verify/[^\s]+', message).group()).path
                    page.goto(base + path)
                    page.get_by_role('button', name='Confirm registration').click()
                    expect(page.get_by_role('heading', name='Your spot is reserved')).to_be_visible()
                    page.get_by_role('link', name='Go to Members Only').click()
                    page.locator('[name=email]').fill(email)
                    page.locator('[name=password]').fill('a good long password')
                    page.get_by_role('button', name='Log in').click()
                    if page.locator('#legacy-continue-btn').is_visible():
                        page.locator('#legacy-continue-btn').click()
                    expect(page.get_by_role('heading', name='My workshops')).to_be_visible()
                    expect(page.get_by_text('Example Child')).to_be_visible()
                    assert page.get_by_text('Website editor').count() == 0
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    if errors:
                        raise AssertionError(errors)
                    page.close()
                browser.close()
        finally:
            server.shutdown()
    print('Workshop calendar browser checks passed.')


if __name__ == '__main__':
    main()
