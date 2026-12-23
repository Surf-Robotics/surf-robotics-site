"""Workshop schedules, registration, and participant accounts."""
import asyncio
import hashlib
import os
import re
import secrets
import smtplib
import ssl
import time
import uuid
from datetime import date, datetime, timezone
from email.message import EmailMessage
from functools import wraps
from urllib.parse import quote

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session
from . import activity, auth, reminders
from .db import get_db

bp = Blueprint('workshops', __name__)
TTL = int(auth.WORKSHOP_PENDING_LIFETIME.total_seconds())


def today():
    from .showcase import PACIFIC
    return datetime.now(PACIFIC).date().isoformat()


def events(upcoming=True):
    query = "SELECT * FROM workshop_events WHERE status='active'"
    params = ()
    if upcoming:
        query += ' AND event_date>=?'
        params = (today(),)
    return [dict(row) for row in get_db().execute(query + ' ORDER BY event_date,event_time,title,id', params)]


def public_events():
    return [dict(id=e['id'], title=e['title'], category=e['category'], date=e['event_date'],
                 displayDate=date.fromisoformat(e['event_date']).strftime('%B %d, %Y'),
                 time=e['event_time'] or 'Pending confirmation', location=e['location'] or 'Pending confirmation',
                 level=e['level'] or 'To be confirmed', description=e['description']) for e in events()]


def principal():
    if g.get('user'):
        return 'team', g.user['id'], g.user['email']
    if g.get('workshop_user'):
        return 'workshop', g.workshop_user['id'], g.workshop_user['email']
    return None


def registration_owners(who):
    """Keep a family's reservations available if they later join the team."""
    linked_id = ''
    if who[0] == 'team':
        row = get_db().execute('SELECT id FROM workshop_accounts WHERE email_hash=?',
                               (email_hash(who[2]),)).fetchone()
        if row:
            linked_id = row['id']
    return who[0], who[1], linked_id


def participant_required(fn):
    @wraps(fn)
    def wrapped(*args, **kwargs):
        if not principal():
            return redirect('/team')
        return fn(*args, **kwargs)
    return wrapped


def email_hash(email):
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


def login(email, password, remember=False):
    address = email.strip().lower()
    db = get_db()
    # Team identities always take precedence; a workshop account cannot bypass them.
    if db.execute('SELECT 1 FROM users WHERE email_hash=? OR lower(email)=?', (email_hash(address), address)).fetchone():
        return False
    row = db.execute('SELECT * FROM workshop_accounts WHERE email_hash=?', (email_hash(address),)).fetchone()
    if not row or not auth.password_matches(row['password_hash'], password):
        return False
    session.clear()
    session.permanent = True
    session['workshop_user_id'], session['workshop_user_version'] = row['id'], row['session_version']
    if remember:
        session['remember_device'] = True
    return True


def queue_mail(recipient, subject, body, expires_at=None, event_id=None):
    # The encrypted body can contain a one-use verification link.
    encrypted = reminders.cipher().encrypt(body.encode())
    get_db().execute('INSERT INTO workshop_mail(id,recipient,subject,body,created_at,expires_at,event_id) VALUES(?,?,?,?,?,?,?)',
                     (uuid.uuid4().hex, recipient, subject, encrypted, int(time.time()), expires_at, event_id))


def process_mail(app):
    with app.app_context():
        db = get_db()
        now = int(time.time())
        # Drop expired pending signups and old sent messages without retaining child data indefinitely.
        db.execute('DELETE FROM workshop_pending WHERE expires_at<?', (now,))
        db.execute('DELETE FROM workshop_mail WHERE sent_at IS NULL AND expires_at IS NOT NULL AND expires_at<?', (now,))
        db.execute('DELETE FROM workshop_mail WHERE sent_at IS NOT NULL AND sent_at<?', (now - 30 * 86400,))
        if not reminders.mail_enabled():
            return
        rows = db.execute('SELECT * FROM workshop_mail WHERE sent_at IS NULL AND (claimed_at IS NULL OR claimed_at<?) ORDER BY created_at LIMIT 25', (now - 120,)).fetchall()
        for row in rows:
            claim = db.execute('UPDATE workshop_mail SET claimed_at=?,attempts=attempts+1 WHERE id=? AND sent_at IS NULL AND (claimed_at IS NULL OR claimed_at<?)', (now, row['id'], now - 120))
            if not claim.rowcount:
                continue
            try:
                message = EmailMessage()
                message['From'] = os.environ['SURF_SMTP_FROM']
                message['To'] = row['recipient']
                message['Subject'] = row['subject']
                message.set_content(reminders.cipher().decrypt(row['body']).decode())
                with smtplib.SMTP_SSL(os.environ['SURF_SMTP_HOST'], 465, timeout=12, context=ssl.create_default_context()) as smtp:
                    smtp.login(os.environ['SURF_SMTP_USER'], os.environ['SURF_SMTP_PASSWORD'])
                    smtp.send_message(message)
            except Exception:
                app.logger.warning('Workshop email could not be sent; it will be retried.')
                continue
            db.execute('UPDATE workshop_mail SET sent_at=?, body=? WHERE id=?', (int(time.time()), b'', row['id']))


async def scheduler(app):
    while True:
        try:
            await asyncio.to_thread(process_mail, app)
        except Exception:
            app.logger.error('Workshop email worker failed. Retrying shortly.')
        await asyncio.sleep(30 if reminders.mail_enabled() else 3600)


def schedule_text(event):
    return (f"{event['title']}\nDate: {event['event_date']}\n"
            f"Time: {event['event_time'] or 'Pending confirmation'}\n"
            f"Location: {event['location'] or 'Pending confirmation'}\n"
            f"Status: {event['status'].title()}\n"
            + (f"Description: {event['description']}\n" if event['description'] else '')
            + (f"Update: {event['update_note']}\n" if event['update_note'] else ''))


def public_origin():
    # Never use the request Host header to construct an account-verification link.
    return current_app.config.get('SURF_PUBLIC_URL', 'https://www.surfbots.org').rstrip('/')


def queue_registration_mail(email, event):
    queue_mail(email, 'Surf Robotics workshop registration',
               'Your workshop registration is confirmed.\n\n' + schedule_text(event) +
               '\nView your registrations at ' + public_origin() + '/team\n', event_id=event['id'])


def signup_form(error='', values=None, status=200):
    return render_template('workshop-signup.html', workshop_events=events(), calendar_events=public_events(),
                           values=values or {}, error=error, mail_enabled=reminders.mail_enabled(),
                           identity=principal()), status


@bp.route('/workshops/register', methods=['GET', 'POST'])
def signup():
    if request.method == 'GET':
        return signup_form(values={'event_id': request.args.get('event', '')})
    values = {key: request.form.get(key, '').strip() for key in ('event_id', 'parent_name', 'children_names', 'email')}
    who = principal()
    if who:
        values['email'] = who[2]
    email = values['email'].lower()
    if not reminders.mail_enabled():
        return signup_form('Registration is temporarily unavailable because email is not configured. Please try again later.', values, 503)
    event = get_db().execute("SELECT * FROM workshop_events WHERE id=? AND status='active' AND event_date>=?", (values['event_id'], today())).fetchone()
    if not event:
        return signup_form('Choose an available upcoming workshop.', values, 400)
    if not 1 <= len(values['parent_name']) <= 120 or not 1 <= len(values['children_names']) <= 500:
        return signup_form('Enter a parent or guardian name and the names of the children attending.', values, 400)
    if len(email) > 254 or not re.fullmatch(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+', email) or any(c in email for c in '\r\n'):
        return signup_form('Enter a valid email address.', values, 400)
    db = get_db()
    if who:
        existing = db.execute('''SELECT 1 FROM workshop_registrations WHERE event_id=?
            AND ((owner_type=? AND owner_id=?) OR (owner_type='workshop' AND owner_id=?))''',
            (event['id'], *registration_owners(who))).fetchone()
        if existing:
            return signup_form('You are already registered for this workshop. View it in your account.', values, 400)
        db.execute('INSERT INTO workshop_registrations VALUES(?,?,?,?,?,?,?)',
                   (uuid.uuid4().hex, event['id'], who[0], who[1], values['parent_name'], values['children_names'], int(time.time())))
        queue_registration_mail(email, event)
        return redirect('/workshops/account?registered=1', code=303)
    if db.execute('SELECT 1 FROM users WHERE email_hash=? OR lower(email)=?', (email_hash(email), email)).fetchone() or db.execute('SELECT 1 FROM workshop_accounts WHERE email_hash=?', (email_hash(email),)).fetchone():
        return signup_form('An account already uses this email. Please sign in before registering for another workshop.', values, 400)
    pending_id = secrets.token_urlsafe(32)
    db.execute('INSERT INTO workshop_pending(id,event_id,email,parent_name,children_names,expires_at) VALUES(?,?,?,?,?,?)',
               (pending_id, event['id'], email, values['parent_name'], values['children_names'], int(time.time()) + TTL))
    session['workshop_pending'] = pending_id
    session.permanent = True
    return redirect('/workshops/password', code=303)


@bp.route('/workshops/password', methods=['GET', 'POST'])
def password():
    pending = get_db().execute('SELECT * FROM workshop_pending WHERE id=? AND expires_at>?', (session.get('workshop_pending', ''), int(time.time()))).fetchone()
    if not pending:
        return redirect('/workshops/register')
    error = ''
    if request.method == 'POST':
        first = request.form.get('password', '')
        if first != request.form.get('confirm_password', ''):
            error = 'The passwords do not match.'
        else:
            try:
                password_hash = auth.new_hash(first)
            except ValueError as exc:
                error = str(exc)
            else:
                if not reminders.mail_enabled():
                    return render_template('workshop-password.html', error='Email is not configured. Please try again later.'), 503
                token = secrets.token_urlsafe(32)
                get_db().execute('UPDATE workshop_pending SET password_hash=?,token_hash=? WHERE id=?',
                                 (password_hash, hashlib.sha256(token.encode()).hexdigest(), pending['id']))
                link = public_origin() + '/workshops/verify/' + quote(token, safe='')
                queue_mail(pending['email'], 'Confirm your Surf Robotics workshop registration',
                           'To confirm your workshop registration, open this link in the same browser where you signed up:\n\n' + link +
                           '\n\nThe link expires in 24 hours. If you did not request this, ignore this message.\n', pending['expires_at'])
                return redirect('/workshops/check-email', code=303)
    return render_template('workshop-password.html', error=error), 400 if error else 200


@bp.get('/workshops/check-email')
def check_email():
    pending = get_db().execute('SELECT password_hash,token_hash FROM workshop_pending WHERE id=? AND expires_at>?',
                               (session.get('workshop_pending', ''), int(time.time()))).fetchone()
    if not pending:
        return redirect('/workshops/register')
    if not pending['password_hash'] or not pending['token_hash']:
        return redirect('/workshops/password')
    return render_template('workshop-check-email.html')


@bp.route('/workshops/verify/<token>', methods=['GET', 'POST'])
def verify(token):
    token_hash = hashlib.sha256(token.encode()).hexdigest()
    pending = get_db().execute('SELECT * FROM workshop_pending WHERE id=? AND token_hash=? AND expires_at>? AND password_hash IS NOT NULL',
        (session.get('workshop_pending', ''), token_hash, int(time.time()))).fetchone()
    if not pending:
        return render_template('workshop-verify.html', invalid=True), 400
    if request.method == 'GET':
        return render_template('workshop-verify.html', token=token)
    db = get_db()
    event = db.execute("SELECT * FROM workshop_events WHERE id=? AND status='active' AND event_date>=?", (pending['event_id'], today())).fetchone()
    if not event:
        abort(409, 'This workshop is no longer available. Please choose another event.')
    email = pending['email']
    if db.execute('SELECT 1 FROM users WHERE email_hash=? OR lower(email)=?', (email_hash(email), email)).fetchone() or db.execute('SELECT 1 FROM workshop_accounts WHERE email_hash=?', (email_hash(email),)).fetchone():
        abort(409, 'An account already uses this email. Please sign in to register.')
    account_id = uuid.uuid4().hex
    db.execute('INSERT INTO workshop_accounts(id,email,email_hash,password_hash,created_at) VALUES(?,?,?,?,?)',
               (account_id, email, email_hash(email), pending['password_hash'], int(time.time())))
    db.execute('INSERT INTO workshop_registrations VALUES(?,?,?,?,?,?,?)',
               (uuid.uuid4().hex, event['id'], 'workshop', account_id, pending['parent_name'], pending['children_names'], int(time.time())))
    db.execute('DELETE FROM workshop_pending WHERE id=?', (pending['id'],))
    queue_registration_mail(email, event)
    session.pop('workshop_pending', None)
    return redirect('/workshops/complete', code=303)


@bp.get('/workshops/complete')
def complete():
    return render_template('workshop-complete.html')


@bp.get('/workshops/account')
@participant_required
def account():
    who = principal()
    rows = get_db().execute('''SELECT e.*,r.parent_name,r.children_names FROM workshop_registrations r
        JOIN workshop_events e ON e.id=r.event_id
        WHERE (r.owner_type=? AND r.owner_id=?) OR (r.owner_type='workshop' AND r.owner_id=?)
        ORDER BY e.event_date DESC,e.title''', registration_owners(who)).fetchall()
    return render_template('workshop-account.html', registrations=rows, team_account=who[0] == 'team')


@bp.post('/workshops/cancel')
@participant_required
def cancel_registration():
    who = principal()
    event_id = request.form.get('event_id', '')
    removed = get_db().execute('''DELETE FROM workshop_registrations WHERE event_id=?
        AND ((owner_type=? AND owner_id=?) OR (owner_type='workshop' AND owner_id=?))''',
        (event_id, *registration_owners(who)))
    if not removed.rowcount:
        abort(404)
    get_db().execute('DELETE FROM workshop_mail WHERE event_id=? AND lower(recipient)=? AND sent_at IS NULL', (event_id, who[2].lower()))
    flash('Your workshop registration was cancelled.')
    return redirect('/workshops/account', code=303)


@bp.get('/team/outreach/workshops')
@auth.member_required
def management():
    db = get_db()
    rows = [dict(row) for row in db.execute('SELECT * FROM workshop_events ORDER BY event_date DESC,title')]
    for event in rows:
        event['registrations'] = db.execute('''SELECT r.parent_name,r.children_names, COALESCE(a.email,u.email) AS email
            FROM workshop_registrations r LEFT JOIN workshop_accounts a ON r.owner_type='workshop' AND a.id=r.owner_id
            LEFT JOIN users u ON r.owner_type='team' AND u.id=r.owner_id WHERE r.event_id=? ORDER BY r.created_at''', (event['id'],)).fetchall()
    return render_template('workshop-management.html', events=rows, mail_enabled=reminders.mail_enabled())


@bp.post('/team/outreach/workshops/save')
@auth.member_required
def save_event():
    fields = {key: request.form.get(key, '').strip() for key in ('title', 'category', 'event_date', 'event_time', 'location', 'level', 'description', 'update_note', 'status')}
    limits = {'title':160, 'category':100, 'event_time':120, 'location':240, 'level':120, 'description':2000, 'update_note':2000}
    if any(len(fields[k]) > n for k, n in limits.items()) or not fields['title'] or not fields['category'] or fields['status'] not in ('active', 'cancelled'):
        abort(400, 'Enter a title and category and check field lengths.')
    try:
        if date.fromisoformat(fields['event_date']).isoformat() != fields['event_date']:
            raise ValueError
    except ValueError:
        abort(400, 'Enter a valid event date.')
    db = get_db()
    ident = request.form.get('id', '')
    old = db.execute('SELECT * FROM workshop_events WHERE id=?', (ident,)).fetchone() if ident else None
    if ident and not old:
        abort(404)
    ident = ident or uuid.uuid4().hex
    values = tuple(fields[key] for key in ('title','category','event_date','event_time','location','level','description','update_note','status'))
    db.execute('''INSERT INTO workshop_events(id,title,category,event_date,event_time,location,level,description,update_note,status,updated_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET title=excluded.title,category=excluded.category,
        event_date=excluded.event_date,event_time=excluded.event_time,location=excluded.location,level=excluded.level,
        description=excluded.description,update_note=excluded.update_note,status=excluded.status,updated_at=excluded.updated_at''',
        (ident, *values, datetime.now(timezone.utc).isoformat(timespec='seconds')))
    if old and any(old[key] != fields[key] for key in fields):
        event = db.execute('SELECT * FROM workshop_events WHERE id=?', (ident,)).fetchone()
        recipients = db.execute('''SELECT DISTINCT COALESCE(a.email,u.email) AS email FROM workshop_registrations r
            LEFT JOIN workshop_accounts a ON r.owner_type='workshop' AND a.id=r.owner_id
            LEFT JOIN users u ON r.owner_type='team' AND u.id=r.owner_id WHERE r.event_id=?''', (ident,)).fetchall()
        for row in recipients:
            if row['email']:
                queue_mail(row['email'], 'Surf Robotics workshop update',
                           'Your workshop details have changed.\n\n' + schedule_text(event) + '\nView the latest details at ' + public_origin() + '/team\n', event_id=ident)
    activity.record('workshop_updated' if old else 'workshop_added', fields['title'])
    flash('Workshop saved. Registered families will receive an email when details change.' if old else 'Workshop added.')
    return redirect('/team/outreach/workshops', code=303)
