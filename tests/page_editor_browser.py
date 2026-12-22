"""Exercise the website editor and its draft preview in a browser."""
from pathlib import Path
from io import BytesIO
import sys
import tempfile
import threading

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server, WSGIRequestHandler

sys.path[:0] = [str(Path(__file__).resolve().parents[1]), str(Path(__file__).resolve().parent)]
from app.db import get_db
from app import reminders, workshops
from test_flask_site import website, login, post


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def main():
    with tempfile.TemporaryDirectory(prefix='page-editor-browser-') as temporary:
        app, _, _ = website.__wrapped__(Path(temporary))
        workshops.today = lambda: '2026-12-21'
        reminders.mail_enabled = lambda: True
        client = app.test_client()
        login(client)
        video = BytesIO(b'\x00\x00\x00\x18ftypmp42' + b'\x00' * 24)
        assert post(client, '/media-library', {'media':(video, 'example.mp4')}, content_type='multipart/form-data').status_code == 302
        with app.app_context():
            media_id = get_db().execute("SELECT id FROM assets WHERE name='example.mp4'").fetchone()[0]
        cookie = client.get_cookie('surf_session').value
        server = make_server('127.0.0.1', 0, app, threaded=True, request_handler=QuietHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_port}'
        try:
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                for width in (1200, 375):
                    context = browser.new_context(viewport={'width': width, 'height': 850})
                    context.add_cookies([{'name': 'surf_session', 'value': cookie, 'url': base}])
                    context.route('https://fonts.googleapis.com/**', lambda route: route.abort())
                    page = context.new_page()
                    errors = []
                    page.on('pageerror', lambda error: errors.append(str(error)))
                    page.goto(base + '/site-editor/pages/sponsors')
                    if page.locator('[data-editor-terms]').is_visible():
                        page.locator('[name=understood]').check()
                        page.get_by_role('button', name='Accept and continue').click()
                    heading = f'Community support {width}'
                    page.locator('.page-copy-field', has_text='Help Us Build Something Bigger').locator('textarea').fill(heading)
                    page.get_by_role('button', name='Add section').click()
                    section = page.locator('#pageSections [data-entry-index]').last
                    section.get_by_label('Heading').fill(f'New section {width}')
                    section.locator('.cms-rich').fill('Added by the team.')
                    section.get_by_role('button', name='Move up').click()
                    page.get_by_role('button', name='Save draft').click()
                    expect(page.get_by_text('Draft saved.', exact=True)).to_be_visible()
                    with page.expect_popup() as popup_info:
                        page.get_by_role('link', name='Preview saved draft').click()
                    popup = popup_info.value
                    expect(popup.get_by_text(heading, exact=True)).to_be_visible()
                    expect(popup.get_by_text(f'New section {width}', exact=True)).to_be_visible()
                    expect(popup.get_by_text('Draft preview.', exact=False)).to_be_visible()
                    popup.close()
                    page.get_by_role('button', name='Publish page').click()
                    expect(page.get_by_text('Page published.', exact=True)).to_be_visible()
                    visitor = browser.new_page(viewport={'width': width, 'height': 850})
                    visitor.goto(base + '/sponsors')
                    expect(visitor.get_by_text(heading, exact=True)).to_be_visible()
                    expect(visitor.get_by_text(f'New section {width}', exact=True)).to_be_visible()
                    if width == 1200:
                        page.goto(base + '/site-editor/pages/live-media')
                        media = page.locator('.page-copy-field', has_text='/10222026TransferPrototype.mp4')
                        media.locator('[data-media-target]').select_option('/media/' + media_id)
                        expect(media.locator('textarea')).to_have_value('/media/' + media_id)
                        page.get_by_role('button', name='Save draft').click()
                        with page.expect_popup() as media_preview:
                            page.get_by_role('link', name='Preview saved draft').click()
                        media_popup = media_preview.value
                        expect(media_popup.locator('video[src="/media/' + media_id + '"]')).to_have_count(1)
                        media_popup.close()
                        page.goto(base + '/site-editor/forms')
                        group = page.locator('#questions-reach-out')
                        page.locator('[data-add-row="questions-reach-out"]').click()
                        question = group.locator('fieldset').last
                        question.get_by_label('Question text').fill('Preferred contact time')
                        question_name = question.get_by_label('Question text').get_attribute('name')
                        question = group.locator('fieldset', has=page.locator(f'input[name="{question_name}"]'))
                        question.get_by_label('Required').check()
                        for _ in range(3):
                            question.get_by_role('button', name='Move up').click()
                        group.locator('fieldset', has=page.locator('input[value="purpose"]')).get_by_role('button', name='Remove question').click()
                        page.get_by_role('button', name='Save forms').click()
                        expect(page.get_by_text('Form text saved.', exact=True)).to_be_visible()
                        visitor.goto(base + '/outreach/reach-out')
                        expect(visitor.get_by_text('Preferred contact time', exact=False)).to_be_visible()
                        assert visitor.locator('.outreach-form-card label[for]').first.inner_text().startswith('Preferred contact time')
                        visitor_errors = []
                        visitor.on('pageerror', lambda error: visitor_errors.append(str(error)))
                        for editor_page, section_name, public_page, removed_selector in [
                            ('outreach', 'Upcoming Events', '/outreach', '#events'),
                            ('resources', 'Inside the feeder', '/resources', '#model'),
                            ('workshop-signup', 'Registration details', '/workshops/register', '.workshop-panel'),
                            ('ai', 'What are you working on?', '/ai', '#chatForm'),
                        ]:
                            page.goto(base + '/site-editor/pages/' + editor_page)
                            row = page.locator('#cmsForm section[data-entry-index]', has=page.get_by_text(section_name, exact=True)).first
                            row.locator('select[name^="visibility__"]').select_option('remove')
                            page.get_by_role('button', name='Publish page').click()
                            expect(page.get_by_text('Page published.', exact=True)).to_be_visible()
                            visitor.goto(base + public_page)
                            expect(visitor.locator(removed_selector)).to_have_count(0)
                            if editor_page == 'workshop-signup':
                                visitor.locator('#signup-cal-days .has-event').first.click()
                            assert not visitor_errors, visitor_errors
                        page.goto(base + '/site-editor/pages/live-media')
                        page.locator('#pageSections > section').first.locator('select[name^="visibility__"]').select_option('remove')
                        page.get_by_role('button', name='Publish page').click()
                        visitor.goto(base + '/live-media')
                        expect(visitor.locator('.broadcast-section')).to_have_count(0)
                        assert not visitor_errors, visitor_errors
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    assert not errors, errors
                    visitor.close()
                    context.close()
                browser.close()
        finally:
            server.shutdown()
    print('Page editor browser checks passed.')


if __name__ == '__main__':
    main()
