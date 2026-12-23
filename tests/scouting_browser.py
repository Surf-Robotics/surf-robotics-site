"""End-to-end scouting checks: python tests/scouting_browser.py (synthetic data)."""
import argparse
from pathlib import Path
import sys
import tempfile
import threading

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(Path(__file__).resolve().parent)]

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server, WSGIRequestHandler
from test_flask_site import website, login, PASSWORD
from test_scouting import create_group
from app.scouting import responses


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--screenshots', type=Path)
    parser.add_argument('--executable', type=Path)
    args = parser.parse_args()
    if args.screenshots:
        args.screenshots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='surf-scouting-browser-') as temporary:
        app, _, _ = website.__wrapped__(Path(temporary))
        client = app.test_client()
        login(client)
        ident = create_group(client)
        cookie = client.get_cookie('surf_session').value
        server = make_server('127.0.0.1', 0, app, threaded=True, request_handler=QuietHandler)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f'http://127.0.0.1:{server.server_port}'
        errors = []
        try:
            with sync_playwright() as playwright:
                options = dict(headless=True)
                if args.executable:
                    options['executable_path'] = str(args.executable.resolve())
                browser = playwright.chromium.launch(**options)
                context = browser.new_context(viewport={'width': 1440, 'height': 1000})
                context.route('https://fonts.googleapis.com/**', lambda route: route.abort())
                context.add_cookies([{'name': 'surf_session', 'value': cookie, 'url': base}])
                page = context.new_page()
                page.on('pageerror', lambda error: errors.append(str(error)))

                def accept_terms(target):
                    dialog = target.locator('[data-editor-terms]')
                    if dialog.is_visible():
                        dialog.locator('[name=understood]').check()
                        dialog.get_by_role('button', name='Accept and continue').click()

                def check_layout(label):
                    assert not page.evaluate('document.documentElement.scrollWidth > innerWidth + 2'), label
                    if args.screenshots:
                        page.screenshot(path=str(args.screenshots / (label + '.png')), full_page=True)

                page.goto(base + '/team')
                accept_terms(page)
                expect(page.locator('form[action="/scouting/groups"]')).to_have_count(0)
                check_layout('members-desktop')
                page.get_by_role('link', name='Open outreach menu', exact=True).click()
                page.wait_for_url(base + '/team/outreach')
                check_layout('outreach-menu-desktop')
                page.set_viewport_size({'width': 390, 'height': 844})
                check_layout('outreach-menu-mobile')
                page.get_by_role('link', name='Open outreach responses', exact=True).click()
                page.wait_for_url(base + '/outreach-responses')
                page.get_by_role('link', name='Back to outreach menu', exact=True).click()
                page.get_by_role('link', name='Open outreach scouting form', exact=True).click()
                page.wait_for_url(base + '/team/outreach/scouting')
                expect(page.get_by_role('heading', name='Scouting forms', exact=True)).to_be_visible()
                check_layout('scouting-mobile')
                page.set_viewport_size({'width': 1440, 'height': 1000})
                check_layout('scouting-desktop')
                page.goto(base + f'/scouting/groups/{ident}/edit')
                expect(page.locator('.scout-question')).to_have_count(11)
                teleop = page.locator('[data-id=teleop_tips]')
                teleop.get_by_label('Question / heading', exact=True).fill('Teleop tips estimate')
                page.locator('[data-id=used_cad]').get_by_role('button', name='Delete question').click()
                page.locator('[data-id=comments] [data-key=type]').select_option('text')
                page.get_by_role('button', name='Add question', exact=True).click()
                custom = page.locator('.scout-question').last
                custom.get_by_label('Question / heading', exact=True).fill('Drive style')
                custom.get_by_label('Question type', exact=True).select_option('checkbox')
                custom.get_by_label('Choice options (one per line)', exact=True).fill('Mecanum\nTank')
                custom.get_by_label('Help text / comments', exact=True).fill('Select all that apply.')
                custom.locator('[data-key=required]').check()
                custom.get_by_role('button', name='Move up', exact=True).click()
                page.set_viewport_size({'width': 390, 'height': 844})
                check_layout('editor-mobile')
                page.get_by_role('button', name='Save scouting form', exact=True).click()
                page.wait_for_url(base + '/team/outreach/scouting#scouting')
                check_layout('scouting-saved-mobile')

                other_tab = context.new_page()
                other_tab.goto(base + '/team')
                accept_terms(other_tab)
                group = page.locator(f'[data-group-id="{ident}"]')
                group.get_by_role('button', name='Start team handoff & log out').click()
                page.wait_for_url(base + '/scouting/fill')
                expect(page.locator('nav.nav')).to_have_count(0)
                expect(other_tab.locator('input[name=email]')).to_be_visible()
                assert (context.request.get(base + '/api/member-session')).status == 401
                page.get_by_role('button', name='Enter fullscreen and begin').click()
                expect(page.locator('#scout-active')).to_be_visible()
                assert page.evaluate('Boolean(document.fullscreenElement)')
                expect(page.get_by_text('Select all that apply.', exact=True)).to_be_visible()

                def fill_team(team_number, auto_tips):
                    page.locator('[name=team_number]').fill(team_number)
                    page.locator('[name=team_name]').fill('Browser Test Team')
                    page.locator('[name=auto_tips]').fill(str(auto_tips))
                    page.locator('[name=teleop_tips]').fill('12')
                    page.locator('[name=flower_intake][value=Yes]').check()
                    page.locator('[name=game_pieces]').select_option('Both')
                    page.locator('[name=autonomous_description]').fill('Consistent autonomous; four tips.')
                    page.locator('[name=auto_rating][value="4"]').check()
                    page.locator('[name=comments]').fill('Ready for competition')

                fill_team('37182', 4)
                check_layout('fullscreen-mobile')
                # A required multi-choice question is also checked by the server.
                page.get_by_role('button', name='Submit scouting response').click()
                expect(page.locator('#scout-submit-error')).to_contain_text('Drive style')
                expect(page.locator('[name=team_number]')).to_have_value('37182')
                page.get_by_label('Mecanum', exact=True).check()
                page.get_by_role('button', name='Submit scouting response').click()
                expect(page.locator('#scout-confirmation')).to_be_visible()
                assert page.evaluate('Boolean(document.fullscreenElement)')
                check_layout('confirmation-mobile')
                page.get_by_role('button', name='Next team', exact=True).click()
                expect(page.locator('[name=team_number]')).to_have_value('')
                expect(page.get_by_label('Mecanum', exact=True)).not_to_be_checked()
                fill_team('37182', 8)
                page.get_by_label('Tank', exact=True).check()
                page.get_by_role('button', name='Submit scouting response').click()
                expect(page.locator('#scout-confirmation')).to_be_visible()
                # Exercise the real API's fullscreenchange event, as with pressing Esc.
                page.evaluate('document.exitFullscreen()')
                page.wait_for_url(base + '/team')
                expect(page.locator('input[name=email]')).to_be_visible()
                assert (context.request.get(base + '/scouting/fill')).status == 403
                page.locator('input[name=email]').fill('attygt520@gmail.com')
                page.locator('input[name=password]').fill(PASSWORD)
                page.get_by_role('button', name='Log in', exact=True).click()
                expect(page.get_by_role('link', name='Open outreach menu', exact=True)).to_be_visible()
                accept_terms(page)
                page.get_by_role('link', name='Open outreach menu', exact=True).click()
                page.get_by_role('link', name='Open outreach scouting form', exact=True).click()
                expect(page.get_by_role('heading', name='Overall results', exact=True)).to_be_visible()
                expect(page.locator('.scout-profile')).to_have_count(1)
                page.locator('.scout-profile > summary').click()
                check_layout('profile-mobile')
                page.goto(base + f'/scouting/groups/{ident}')
                expect(page.locator('.scout-response')).to_have_count(2)
                check_layout('results-mobile')
                page.set_viewport_size({'width': 1440, 'height': 1000})
                check_layout('results-desktop')
                page.on('dialog', lambda dialog: dialog.accept())
                page.get_by_role('button', name='Delete response', exact=True).first.click()
                expect(page.locator('.scout-response')).to_have_count(1)
                page.get_by_role('button', name='Delete group & results', exact=True).click()
                page.wait_for_url(base + '/team/outreach/scouting#scouting-results')
                expect(page.locator('.scout-profile')).to_have_count(0)
                with app.app_context():
                    assert responses() == []
                browser.close()
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)
        assert errors == [], errors
        print('PASS: outreach menu navigation, editable questions, mobile/desktop layouts, logout across tabs, Fullscreen API, validation, confirmation, next team, sign-in, profiles, and deletion.')


if __name__ == '__main__':
    main()
