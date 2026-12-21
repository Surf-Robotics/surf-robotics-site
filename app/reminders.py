"""Opt-in livestream reminders, scoped to a Google viewer rather than a team member."""
import asyncio
import base64
from datetime import date, datetime, timedelta, timezone
from email.message import EmailMessage
import hashlib
import json
import os
import smtplib
import ssl
import time
from urllib.parse import urlencode

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from flask import Blueprint, Response, abort, current_app, redirect, request, session
from icalendar import Calendar, Event, Alarm

from . import showcase
from .db import get_db

bp = Blueprint('reminders', __name__, url_prefix='/live-media')
WATCH = 'https://www.surfbots.org/live-media#streams'
TIMINGS = {'1440': '24 hours before', '60': '1 hour before', '15': '15 minutes before', 'live': 'When the livestream starts'}
SMTP_FIELDS = ('SURF_SMTP_HOST', 'SURF_SMTP_USER', 'SURF_SMTP_PASSWORD', 'SURF_SMTP_FROM')


def mail_enabled():
    return all(os.environ.get(name) for name in SMTP_FIELDS)


def cipher():
    key = current_app.secret_key
    if isinstance(key, str):
        key = key.encode()
    material = HKDF(algorithm=hashes.SHA256(), length=32, salt=None,
                    info=b'surf/livestream-reminders/v1').derive(key)
    return Fernet(base64.urlsafe_b64encode(material))


def viewer_login(claims):
    # No subscriber record is created at sign-in. The browser keeps the sealed
    # address only until sign-out or expiry of the viewer session.
    session['viewer_id'] = hashlib.sha256(claims['sub'].encode()).hexdigest()
    session['viewer_contact'] = cipher().encrypt(claims['email'].strip().encode()).decode()
    session['reminder_prompt'] = True


def viewer_id():
    if session.get('viewer_until', 0) > time.time() and session.get('viewer_contact'):
        return session.get('viewer_id')


def event_key(event):
    return hashlib.sha256((event['day'] + '/' + event['name']).encode()).hexdigest()


def dates(event):
    if not event['start']:
        day = date.fromisoformat(event['day'])
        return day, day + timedelta(days=1)
    start = datetime.fromisoformat(event['timestamp']).astimezone(timezone.utc)
    return start, start + timedelta(hours=1)


def calendar_details(event, zh=False):
    if event['start']:
        return '预留一小时，结束时间待定。' if zh else 'One-hour calendar hold. End time is unconfirmed.'
    return '开始时间待定，请稍后查看并更新日历。' if zh else 'Start time pending. Check back and update your calendar when confirmed.'


def google_calendar(event, zh=False):
    fmt = '%Y%m%dT%H%M%SZ' if event['start'] else '%Y%m%d'
    return 'https://calendar.google.com/calendar/render?' + urlencode({
        'action': 'TEMPLATE', 'text': event['name'],
        'dates': '/'.join(value.strftime(fmt) for value in dates(event)),
        'details': calendar_details(event, zh) + '\n' + WATCH, 'location': WATCH})


def preferences(event):
    user = viewer_id()
    row = get_db().execute('SELECT * FROM livestream_reminders WHERE viewer=?', (user,)).fetchone() if user else None
    current = row and (row['event_key'] == event_key(event) or row['future'])
    return dict(verified=bool(user), saved=bool(row), current=bool(current),
                selected=json.loads(row['offsets']) if current else [],
                future=bool(row and row['future']), language=row['language'] if row else None,
                timings=TIMINGS, enabled=mail_enabled(), key=event_key(event))


@bp.get('/event.ics')
def calendar_download():
    event = showcase.broadcast()
    if event['state'] == 'ended':
        abort(410)
    calendar = Calendar()
    calendar.add('prodid', '-//Surf Robotics//FTC Team 37182//EN')
    calendar.add('version', '2.0')
    entry = Event()
    start, end = dates(event)
    entry.add('uid', event_key(event) + '@surfbots.org')
    entry.add('dtstamp', datetime.now(timezone.utc))
    entry.add('dtstart', start)
    entry.add('dtend', end)
    entry.add('summary', event['name'])
    entry.add('description', calendar_details(event, request.args.get('lang') == 'zh-CN') + '\n' + WATCH)
    entry.add('url', WATCH)
    entry.add('transp', 'TRANSPARENT')
    if event['start']:
        for offset in preferences(event)['selected']:
            if offset != 'live':
                alarm = Alarm()
                alarm.add('action', 'DISPLAY')
                alarm.add('description', event['name'])
                alarm.add('trigger', -timedelta(minutes=int(offset)))
                entry.add_component(alarm)
    calendar.add_component(entry)
    return Response(calendar.to_ical(), mimetype='text/calendar',
                    headers={'Content-Disposition': 'attachment; filename="surf-robotics.ics"'})


@bp.post('/reminders')
def save():
    user = viewer_id()
    if not user:
        abort(403, 'Please sign in with Google again.')
    event = showcase.broadcast()
    db = get_db()
    if request.form.get('action') == 'cancel':
        db.execute('DELETE FROM livestream_reminders WHERE viewer=?', (user,))
        session['reminder_status'] = 'cancelled'
    else:
        if request.form.get('event_key') != event_key(event) or event['state'] == 'ended':
            abort(409, 'The event has changed. Please reload Live & Media.')
        offsets = set(request.form.getlist('offset'))
        if not offsets or not offsets.issubset(TIMINGS):
            abort(400, 'Choose one or more reminder times.')
        lang = request.form.get('language', 'en')
        if lang not in ('en', 'zh-CN'):
            abort(400)
        if request.form.get('consent') != 'yes':
            abort(400, 'Please confirm you want email reminders.')
        db.execute('''INSERT INTO livestream_reminders
            (viewer,address,event_key,event_day,offsets,future,language,updated)
            VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(viewer) DO UPDATE SET
            address=excluded.address,event_key=excluded.event_key,event_day=excluded.event_day,
            offsets=excluded.offsets,future=excluded.future,language=excluded.language,updated=excluded.updated''',
            (user, session['viewer_contact'].encode(), event_key(event), event['day'],
             json.dumps(sorted(offsets)), int(request.form.get('future') == 'yes'), lang, int(time.time())))
        session['reminder_status'] = 'saved'
    return redirect('/live-media#streams', code=303)


def counts():
    event = showcase.broadcast()
    db = get_db()
    row = db.execute('''SELECT count(*) AS subscribers, coalesce(sum(future),0) AS recurring
        FROM livestream_reminders WHERE event_key=? OR future=1''', (event_key(event),)).fetchone()
    sent = db.execute('SELECT count(*) FROM livestream_deliveries WHERE event_key=? AND sent IS NOT NULL',
                      (event_key(event),)).fetchone()[0]
    return dict(row, enabled=mail_enabled(), sent=sent)


def due(event, row, now):
    if event['state'] == 'ended':
        return
    offsets = json.loads(row['offsets'])
    if event['state'] == 'live':
        if 'live' in offsets:
            yield 'live'
        return
    if not event['start']:
        return
    start = datetime.fromisoformat(event['timestamp']).timestamp()
    for offset in offsets:
        if offset == 'live':
            continue
        target = start - int(offset) * 60
        if row['updated'] <= target <= now < min(start, target + 300):
            yield offset


def deliver(event, row, timing):
    zh = row['language'] == 'zh-CN'
    label = {'1440':'直播前 24 小时','60':'直播前 1 小时','15':'直播前 15 分钟','live':'正在直播'}[timing] if zh else (
        'Live now' if timing == 'live' else TIMINGS[timing])
    message = EmailMessage()
    message['From'] = os.environ['SURF_SMTP_FROM']
    message['To'] = cipher().decrypt(row['address']).decode()
    message['Subject'] = f"Surf Robotics · {event['name']} · {label}"
    schedule = f"{event['day']} {event['start']} PT" if event['start'] else event['day']
    manage = '登录后可修改或取消提醒' if zh else 'Sign in to change or cancel reminders'
    message.set_content(f"{event['name']}\n{schedule}\n{label}\n{WATCH}\n\n{manage}\nhttps://www.surfbots.org/live-media#reminders")
    with smtplib.SMTP_SSL(os.environ['SURF_SMTP_HOST'], 465, timeout=12, context=ssl.create_default_context()) as smtp:
        smtp.login(os.environ['SURF_SMTP_USER'], os.environ['SURF_SMTP_PASSWORD'])
        smtp.send_message(message)


def process(app):
    with app.app_context():
        db = get_db()
        event = showcase.broadcast()
        key = event_key(event)
        cutoff = (datetime.now(showcase.PACIFIC).date() - timedelta(days=7)).isoformat()
        if db.execute('SELECT 1 FROM livestream_reminders WHERE future=0 AND event_day<? LIMIT 1', (cutoff,)).fetchone():
            db.execute('DELETE FROM livestream_reminders WHERE future=0 AND event_day<?', (cutoff,))
        if not mail_enabled() or event['state'] == 'ended':
            return
        rows = db.execute('SELECT * FROM livestream_reminders WHERE event_key=? OR future=1', (key,)).fetchall()
        for row in rows:
            now = int(time.time())
            for timing in due(event, row, now):
                identity = (row['viewer'], key, timing)
                # Atomically claim each send across overlapping deployment workers.
                claimed = db.execute('''INSERT INTO livestream_deliveries(viewer,event_key,timing,claimed)
                    SELECT viewer,?,?,? FROM livestream_reminders WHERE viewer=? AND updated=?
                    ON CONFLICT(viewer,event_key,timing) DO UPDATE SET claimed=excluded.claimed
                    WHERE sent IS NULL AND claimed<excluded.claimed-90''',
                    (key, timing, now, row['viewer'], row['updated']))
                if not claimed.rowcount:
                    continue
                try:
                    deliver(event, row, timing)
                except (OSError, smtplib.SMTPException, InvalidToken, ValueError):
                    app.logger.warning('Livestream reminder could not be sent. Check SMTP configuration.')
                    continue
                db.execute('UPDATE livestream_deliveries SET sent=? WHERE viewer=? AND event_key=? AND timing=?',
                           (now, *identity))


async def scheduler(app):
    while True:
        try:
            await asyncio.to_thread(process, app)
        except Exception:
            app.logger.error('Livestream reminder worker failed. Retrying shortly.')
        await asyncio.sleep(30 if mail_enabled() else 3600)
