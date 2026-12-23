"""One-use proof-bound handoff from browser Google sign-in to Surf Chat."""
import hashlib
import hmac
import re
import secrets
import time

from flask import Blueprint, abort, current_app, g, redirect, render_template, request, session, url_for
from itsdangerous import BadSignature, URLSafeTimedSerializer

from . import auth
from .db import get_db

bp = Blueprint('desktop_auth', __name__)
COOKIE = 'surf_desktop_google'
TTL = 300


def signer():
    return URLSafeTimedSerializer(current_app.secret_key, salt='surf-desktop-google-v1')


def json_input():
    if not request.is_json or not request.content_length or request.content_length > 2048:
        abort(400, 'Invalid desktop sign-in request.')
    value = request.get_json(silent=True)
    if not isinstance(value, dict):
        abort(400, 'Invalid desktop sign-in request.')
    return value


def pending(ident):
    if not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}', ident):
        abort(400, 'Invalid desktop sign-in request.')
    row = get_db().execute('SELECT * FROM desktop_signins WHERE id=?', (ident,)).fetchone()
    if not row or row['expires_at'] <= int(time.time()):
        abort(410, 'This sign-in request expired. Start Google sign-in again in Surf Chat.')
    if row['consumed_at'] is not None:
        abort(409, 'This sign-in request has already been used.')
    return row


@bp.post('/auth/desktop/start')
def start():
    # No browser session is trusted here. The app proves possession at exchange.
    data = json_input()
    if not current_app.config.get('GOOGLE_CLIENT_ID'):
        abort(503, 'Google sign-in is not configured. Use your email and password.')
    challenge = data.get('challenge')
    if not isinstance(challenge, str) or not re.fullmatch(r'[a-f0-9]{64}', challenge):
        abort(400, 'Invalid desktop sign-in challenge.')
    if not isinstance(data.get('remember_device', False), bool):
        abort(400, 'Invalid remember-device setting.')
    auth.throttle_login()
    now = int(time.time())
    get_db().execute('DELETE FROM desktop_signins WHERE expires_at<=?', (now,))
    ident = secrets.token_urlsafe(32)
    get_db().execute('INSERT INTO desktop_signins(id,challenge,expires_at,remember_device) VALUES(?,?,?,?)',
                     (ident, challenge, now + TTL, int(data.get('remember_device', False))))
    return {'id':ident, 'expires_in':TTL, 'authorize_path':url_for('desktop_auth.google', ident=ident)}


@bp.get('/auth/desktop/google/<ident>')
def google(ident):
    pending(ident)
    if not current_app.config.get('GOOGLE_CLIENT_ID'):
        abort(503, 'Google sign-in is not configured.')
    nonce = secrets.token_urlsafe(32)
    response = current_app.make_response(render_template('desktop-google.html', google_nonce=nonce, hide_navigation=True))
    options = dict(max_age=TTL, secure=True, httponly=True, samesite='None', path='/auth/google/callback')
    response.set_cookie('surf_google_nonce', nonce, **options)
    response.set_cookie(COOKIE, signer().dumps({'id':ident, 'nonce':nonce}), **options)
    return response


def verified_google_request(nonce):
    """Called only after Google's token, nonce, and enabled member are verified."""
    value = request.cookies.get(COOKIE)
    if not value:
        return None
    try:
        payload = signer().loads(value, max_age=TTL)
    except BadSignature:
        abort(400, 'Desktop sign-in expired. Start Google sign-in again in Surf Chat.')
    if not hmac.compare_digest(str(payload.get('nonce', '')), nonce):
        abort(400, 'Desktop Google sign-in could not be verified.')
    pending(payload.get('id'))
    return payload['id']


@bp.route('/auth/desktop/approve/<ident>', methods=['GET', 'POST'])
@auth.member_required
def approve(ident):
    row = pending(ident)
    if session.get('desktop_google_verified') != ident or session.get('auth_method') != 'google':
        abort(403, 'Complete Google sign-in from the Surf Chat app first.')
    if request.method == 'POST':
        if row['approved_at'] is not None:
            abort(409, 'This sign-in request has already been approved.')
        get_db().execute('UPDATE desktop_signins SET member_id=?,member_version=?,approved_at=? WHERE id=?',
                         (g.user['id'], str(g.user['session_version']), int(time.time()), ident))
        session.pop('desktop_google_verified', None)
        return render_template('desktop-approve.html', complete=True, hide_navigation=True)
    return render_template('desktop-approve.html', complete=False, ident=ident,
                           remember_device=bool(row['remember_device']), hide_navigation=True)


@bp.post('/auth/desktop/exchange')
def exchange():
    data = json_input()
    row = pending(data.get('id'))
    verifier = data.get('verifier')
    if not isinstance(verifier, str) or not re.fullmatch(r'[A-Za-z0-9_-]{43,128}', verifier):
        abort(400, 'Invalid desktop sign-in proof.')
    challenge = hashlib.sha256(verifier.encode()).hexdigest()
    if not hmac.compare_digest(challenge, row['challenge']):
        abort(403, 'Invalid desktop sign-in proof.')
    if row['approved_at'] is None:
        return {'status':'pending'}, 202
    member = get_db().execute('SELECT id,session_version,disabled FROM users WHERE id=?', (row['member_id'],)).fetchone()
    if not member or member['disabled'] or str(member['session_version']) != row['member_version']:
        abort(403, 'This membership session was revoked. Sign in again.')
    # The request transaction serializes consumption; a replay cannot mint a session.
    get_db().execute('UPDATE desktop_signins SET consumed_at=? WHERE id=?', (int(time.time()), row['id']))
    session.clear()
    session.permanent = True
    session.update(user_id=member['id'], user_version=member['session_version'], auth_method='google')
    if row['remember_device']:
        session['remember_device'] = True
    auth.csrf_token()
    return {'status':'signed_in'}
