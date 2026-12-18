"""Browser regression checks for incremental lists, using temporary synthetic data."""
import argparse
from pathlib import Path
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server, WSGIRequestHandler
from app import store
from test_flask_site import website, login


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--executable', type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='pagination-browser-') as temporary:
        site, _, _ = website.__wrapped__(Path(temporary))
        posts = [{'id':f'post{i:02}', 'title':f'Update {i}', 'category':'Software' if i == 15 else 'Hardware',
                  'date':f'2026-11-{i+1:02}', 'excerpt':'Summary',
                  'body':'A résumé of our old robot' if i == 15 else 'Build notes',
                  'status':'published'} for i in range(18)]
        rows = [{'id':f'request{i:02}', 'created_at':f'2026-10-{i//24+1:02}T{i%24:02}:00:00Z',
                 'email':'member@example.com', 'name':f'Member {i}',
                 'vendor':'Rare Vendor' if i == 0 else 'Parts Store', 'link':'https://example.com/part',
                 'specifications':'', 'quantity':str(i+1), 'urgency':'Not Urgent',
                 'usage':'Robot', 'comments':'', 'ordered':'No'} for i in range(70)]
        with site.app_context():
            store.save_records('posts', posts)
            store.save_records('materials', rows)
        client = site.test_client()
        login(client)
        cookie = client.get_cookie('surf_session').value
        server = make_server('127.0.0.1', 0, site, threaded=True, request_handler=QuietHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f'http://127.0.0.1:{server.server_port}'
        errors = []
        try:
            with sync_playwright() as playwright:
                options = {'headless':True}
                if args.executable:
                    options['executable_path'] = str(args.executable.resolve())
                browser = playwright.chromium.launch(**options)
                context = browser.new_context(viewport={'width':1100, 'height':700})
                context.route('https://fonts.googleapis.com/**', lambda route: route.abort())
                context.add_cookies([{'name':'surf_session', 'value':cookie, 'url':base}])
                page = context.new_page()
                page.on('pageerror', lambda error: errors.append(str(error)))

                page.goto(base + '/blog')
                expect(page.locator('.blog-card')).to_have_count(6)
                page.locator('#blog-search').fill('RÉSUMÉ')
                expect(page.locator('.blog-card')).to_have_count(1)
                expect(page.locator('#post-post15')).to_be_visible()
                assert page.url == base + '/blog'
                page.locator('#blog-search').fill('')
                expect(page.locator('.blog-card')).to_have_count(6)
                page.locator('#blog-load-more').evaluate('(element) => element.scrollIntoView()')
                page.wait_for_function("document.querySelectorAll('.blog-card').length >= 12")
                if page.locator('.blog-card').count() < 18:
                    page.locator('#blog-load-more').evaluate('(element) => element.scrollIntoView()')
                expect(page.locator('.blog-card')).to_have_count(18)
                later = page.locator('.blog-card').filter(has=page.locator('#post-post15'))
                assert later.locator('.blog-comment-form [name=csrf_token]').count() == 1
                later.locator('.blog-comments > summary').click()
                later.locator('[name=comment]').fill('A thoughtful comment')
                later.locator('.blog-comment-form button').click()
                expect(page.locator('#comment-confirm-modal')).to_be_visible()
                page.locator('#comment-confirm-no').click()
                page.locator('#comment-error-close').click()
                assert page.url == base + '/blog'

                page.goto(base + '/blog#post-post17')
                expect(page.locator('#post-post17')).to_be_visible()
                expect(page.locator('#post-post17')).to_be_in_viewport()

                page.goto(base + '/blog')
                failed = []
                def fail_once(route):
                    if not failed:
                        failed.append(True)
                        route.abort()
                    else:
                        route.continue_()
                page.route('**/api/blog/posts?**', fail_once)
                page.locator('#blog-load-more').evaluate('(element) => element.scrollIntoView()')
                expect(page.locator('#blog-loading-status')).to_have_text('Could not load posts. Please try again.')
                page.locator('#blog-load-more').click()
                page.wait_for_function("document.querySelectorAll('.blog-card').length >= 12")
                page.unroute('**/api/blog/posts?**', fail_once)

                page.goto(base + '/materials')
                dialog = page.locator('[data-editor-terms]')
                if dialog.is_visible():
                    page.locator('[name=understood]').check()
                    page.get_by_role('button', name='Accept and continue', exact=True).click()
                expect(page.locator('#materials-rows tr[data-id]')).to_have_count(30)
                page.locator('#materials-search').fill('Rare Vendor')
                expect(page.locator('#materials-rows tr[data-id]')).to_have_count(1)
                expect(page.locator('#materials-rows tr[data-id]')).to_have_attribute('data-id', 'request00')
                assert page.url == base + '/materials'
                page.locator('#materials-search').fill('')
                expect(page.locator('#materials-rows tr[data-id]')).to_have_count(30)
                page.locator('#materials-load-more').evaluate('(element) => element.scrollIntoView()')
                page.wait_for_function("document.querySelectorAll('#materials-rows tr[data-id]').length >= 60")
                if page.locator('#materials-rows tr[data-id]').count() < 70:
                    page.locator('#materials-load-more').evaluate('(element) => element.scrollIntoView()')
                expect(page.locator('#materials-rows tr[data-id]')).to_have_count(70)
                row = page.locator('#materials-rows tr[data-id=request00]')
                row.locator('.materials-row-number').click()
                expect(row.locator('td.materials-selected-cell')).not_to_have_count(0)
                quantity = row.locator('[data-field=quantity]')
                quantity.dblclick()
                quantity.locator('input').fill('42')
                quantity.locator('input').press('Enter')
                expect(quantity).to_have_text('42')
                assert page.url == base + '/materials'
                assert not errors, errors
                browser.close()
        finally:
            server.shutdown()
    print('Browser checks passed: incremental loading, search, deep links, retry, comments, selection, and editing.')


if __name__ == '__main__':
    main()
