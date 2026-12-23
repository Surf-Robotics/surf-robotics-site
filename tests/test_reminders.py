from datetime import datetime, date, timedelta, timezone
from urllib.parse import parse_qs, urlsplit
import time

from bs4 import BeautifulSoup
from icalendar import Calendar

from app import reminders, showcase, store
from app.db import get_db
from test_flask_site import website, csrf, login, post


def google(client, monkeypatch, account='viewer'):
    from google.oauth2 import id_token
    client.application.config['GOOGLE_CLIENT_ID'] = 'example'
    token = csrf(client, '/live-media/register?reminders=1')
    with client.session_transaction() as state:
        nonce = state['viewer_nonce']
    monkeypatch.setattr(id_token, 'verify_oauth2_token', lambda *args: dict(
        nonce=nonce, sub=account, email=account+'@example.org', email_verified=True))
    response = client.post('/live-media/register', data=dict(csrf_token=token, credential='test'))
    assert response.location == '/live-media#reminders'


def form(event):
    return dict(event_key=reminders.event_key(event), consent='yes', offset=['60','15','live'], language='zh-CN')


def test_calendar_pending_and_confirmed(website, monkeypatch):
    app, _, _ = website
    client = app.test_client()
    event = dict(showcase.DEFAULT_EVENT, day='2099-05-21', name='Team <A>, B; C')
    with app.app_context():
        store.set_setting('broadcast', event)
    page = BeautifulSoup(client.get('/live-media').data, 'html.parser')
    google_url = page.select_one('.calendar-options a')['href']
    params = parse_qs(urlsplit(google_url).query)
    assert params['dates'] == ['20990521/20990522'] and params['text'] == [event['name']]
    response = client.get('/live-media/event.ics')
    assert response.mimetype == 'text/calendar' and response.cache_control.no_store
    entry = Calendar.from_ical(response.data).walk('VEVENT')[0]
    assert entry.decoded('dtstart') == date(2099, 5, 21)
    assert not entry.walk('VALARM')
    google(client, monkeypatch)
    assert post(client, '/live-media/reminders', form(event)).status_code == 303
    with app.app_context():
        store.set_setting('broadcast', dict(event, start='09:15'))
    entry = Calendar.from_ical(client.get('/live-media/event.ics?lang=zh-CN').data).walk('VEVENT')[0]
    assert entry.decoded('dtstart') == datetime(2099, 5, 21, 16, 15, tzinfo=timezone.utc)
    assert {a.decoded('trigger') for a in entry.walk('VALARM')} == {-timedelta(hours=1), -timedelta(minutes=15)}
    assert '预留' in entry['description']


def test_consent_isolation_edit_and_cancel(website, monkeypatch):
    app, _, _ = website
    client = app.test_client()
    fields = form(showcase.DEFAULT_EVENT)
    path = '/live-media/reminders'
    assert post(client, path, fields).status_code == 403
    google(client, monkeypatch)
    assert client.post(path, data=fields).status_code == 400
    assert post(client, path, dict(fields,consent='')).status_code == 400
    assert post(client, path, dict(fields,offset=['bad'])).status_code == 400
    assert post(client, path, dict(fields,event_key='old')).status_code == 409
    with app.app_context():
        assert reminders.counts()['subscribers'] == 0
    assert post(client, path, fields).status_code == 303
    assert b'Reminder preferences saved' in client.get('/live-media').data
    assert post(client, path, dict(fields,offset=['live'],future='yes')).status_code == 303
    other = app.test_client()
    google(other, monkeypatch, 'second')
    assert b'Cancel all my reminders' not in other.get('/live-media').data
    with app.app_context():
        assert reminders.counts()['recurring'] == 1
        row = get_db().execute('SELECT * FROM livestream_reminders').fetchone()
        assert b'viewer@example.org' not in row['address']
        assert row['offsets'] == '["live"]'
    editor = app.test_client()
    login(editor)
    dashboard = editor.get('/site-editor/settings').data
    assert b'1</strong> viewers opted in' in dashboard and b'viewer@example.org' not in dashboard
    assert post(client, path, dict(action='cancel')).status_code == 303
    with app.app_context():
        assert reminders.counts()['subscribers'] == 0


def test_delivery_simulation(website, monkeypatch):
    app, _, _ = website
    client = app.test_client()
    google(client, monkeypatch)
    event = dict(showcase.DEFAULT_EVENT, day='2099-01-02', start='12:00')
    with app.app_context():
        store.set_setting('broadcast', event)
        start = datetime.fromisoformat(showcase.broadcast()['timestamp']).timestamp()
    assert post(client, '/live-media/reminders', form(event)).status_code == 303
    messages = []
    class FakeSMTP:
        def __init__(self,*args,**kwargs): pass
        def __enter__(self): return self
        def __exit__(self,*args): pass
        def login(self,*args): pass
        def send_message(self,message): messages.append(message)
    monkeypatch.setattr(reminders.smtplib,'SMTP_SSL',FakeSMTP)
    monkeypatch.setattr(time,'time',lambda:start-3600)
    for field in reminders.SMTP_FIELDS:
        monkeypatch.delenv(field,raising=False)
    reminders.process(app)
    assert not messages
    for field in reminders.SMTP_FIELDS:
        monkeypatch.setenv(field, 'test@example.org')
    reminders.process(app)
    reminders.process(app)
    assert len(messages)==1 and '直播前 1 小时' in messages[0]['Subject']
    with app.app_context():
        store.set_setting('broadcast',dict(event,state='live'))
    reminders.process(app)
    reminders.process(app)
    assert len(messages)==2 and '正在直播' in messages[1]['Subject']
    assert messages[1]['To']=='viewer@example.org'
    assert reminders.WATCH in messages[1].get_content()
