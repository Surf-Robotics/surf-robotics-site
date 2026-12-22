"""Run with python tests/language_browser.py after installing Playwright Chromium."""
from pathlib import Path
import re
import sys
import tempfile
import threading
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server, WSGIRequestHandler

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from test_flask_site import website
from app import reminders, workshops
from app.db import get_db


class QuietHandler(WSGIRequestHandler):
    def log_request(self, *args, **kwargs):
        pass


def check(page, app):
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
    expect(page.locator('#dialog-date')).to_have_text('2027年2月14日')
    expect(page.locator('#dialog-title')).to_contain_text('3D 打印')
    page.locator('#dialog-reserve-btn').click()
    expect(page.locator('h1')).to_have_text('预约名额')
    expect(page.locator('#signup-cal-month')).to_have_text('2027年2月')
    expect(page.locator('#workshop-event option:checked')).to_contain_text('3D 打印')
    page.locator('#signup-cal-next').click()
    expect(page.locator('#signup-cal-month')).to_have_text('2027年3月')
    expect(page.locator('#signup-cal-days .has-event')).to_have_attribute('aria-label', '2027年3月6日：2 场工作坊')
    page.locator('#signup-cal-days .has-event').click()
    expect(page.locator('#signup-cal-selection')).to_have_text('请选择 2027年3月6日的 2 场工作坊之一。')
    page.locator('#workshop-event').select_option('workshop-robotics')
    expect(page.locator('#signup-cal-selection')).to_have_text('已选择 2027年3月6日的免费社区机器人工作坊：机器人技术。')
    page.locator('#signup-cal-prev').click()
    page.locator('#signup-cal-days .has-event').click()
    expect(page.locator('#signup-cal-selection')).to_have_text('已选择 2027年2月14日的免费社区机器人工作坊：3D 打印。')
    expect(page.locator('[name=children_names]')).to_have_attribute('placeholder', '请输入每个孩子的姓名')
    page.locator('[name=parent_name]').fill('Home')
    page.locator('[name=children_names]').fill('Outreach')
    email = f'language-{page.viewport_size["width"]}@example.org'
    page.locator('[name=email]').fill(email)
    page.locator('.language-switch [lang="en"]').click()
    expect(page.locator('h1')).to_have_text('Reserve a spot')
    expect(page.locator('[name=parent_name]')).to_have_value('Home')
    expect(page.locator('[name=children_names]')).to_have_value('Outreach')
    expect(page.locator('[name=children_names]')).to_have_attribute('placeholder', "Enter each child's name")
    page.locator('.language-switch [lang="zh-CN"]').click()
    expect(page.locator('h1')).to_have_text('预约名额')
    expect(page.get_by_text('报名即表示您同意接收有关此工作坊的邮件。完成预约前，您需要确认邮箱地址。')).to_be_visible()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.locator('.workshop-form button[type=submit]').click()
    expect(page.locator('h1')).to_have_text('创建密码')
    page.locator('[name=password]').fill('a good long password')
    page.locator('[name=confirm_password]').fill('different password')
    page.locator('.workshop-form button[type=submit]').click()
    expect(page.locator('.workshop-error')).to_have_text('两次输入的密码不一致。')
    page.locator('[name=password]').fill('a good long password')
    page.locator('[name=confirm_password]').fill('a good long password')
    page.locator('.workshop-form button[type=submit]').click()
    expect(page.locator('h1')).to_have_text('请查收邮件')
    expect(page.get_by_text('确认后，您可以使用邮箱和密码登录队员专区', exact=False)).to_be_visible()
    with app.app_context():
        row = get_db().execute("SELECT body FROM workshop_mail WHERE recipient=? AND subject LIKE 'Confirm%'", (email,)).fetchone()
        message = reminders.cipher().decrypt(row['body']).decode()
    path = urlsplit(re.search(r'https://[^\s]+/workshops/verify/[^\s]+', message).group()).path
    page.goto(path)
    expect(page.locator('h1')).to_have_text('确认邮箱')
    page.locator('.workshop-form button[type=submit]').click()
    expect(page.locator('h1')).to_have_text('名额已预约')
    page.locator('a[href="/team"]').last.click()
    page.locator('[name=email]').fill(email)
    page.locator('[name=password]').fill('a good long password')
    page.locator('#member-login-form button[type=submit]').click()
    if page.locator('#legacy-continue-btn').is_visible():
        page.locator('#legacy-continue-btn').click()
    expect(page.locator('h1')).to_have_text('我的工作坊')
    expect(page.locator('[translate=no]', has_text='Home')).to_be_visible()
    expect(page.locator('[translate=no]', has_text='Outreach')).to_be_visible()
    expect(page.locator('.workshop-list p', has=page.get_by_text('最新动态：'))).to_contain_text('首页')
    page.locator('.language-switch [lang="en"]').click()
    expect(page.locator('h1')).to_have_text('My workshops')
    expect(page.locator('[translate=no]', has_text='Home')).to_be_visible()
    expect(page.locator('[translate=no]', has_text='Outreach')).to_be_visible()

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
        workshops.today = lambda: '2026-12-21'
        reminders.mail_enabled = lambda: True
        with app.app_context():
            get_db().execute("""INSERT INTO workshop_events(id,title,category,event_date)
                VALUES('second-robotics','Another robotics workshop','Robotics','2027-03-06')""")
            get_db().execute("UPDATE workshop_events SET update_note='Home' WHERE id='workshop-print'")
        server = make_server('127.0.0.1', 0, app, threaded=True, request_handler=QuietHandler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch()
        try:
            for width in (375, 1366):
                page = browser.new_page(base_url=f'http://127.0.0.1:{server.server_port}',
                                        viewport={'width': width, 'height': 850})
                check(page, app)
                page.close()
        finally:
            browser.close()
            server.shutdown()
