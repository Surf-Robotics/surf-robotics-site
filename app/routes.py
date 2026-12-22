"""Public pages and member workflows."""
import hashlib
import hmac
import re
import secrets
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from flask import Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request, session, send_from_directory
from . import activity, auth, materials, rendering as r, store, showcase, reminders
from .db import get_db, storage_lock
from .media import serve_asset

bp = Blueprint('site', __name__)


@bp.get('/health')
def health():
    get_db().execute('SELECT 1')
    return {'status': 'ok'}


@bp.get('/')
@bp.get('/index.html')
def home():
    if not store.page('home'):
        return render_template('error.html', title='Website setup', message='The website content has not been imported yet.'), 503
    return r._render_home_page()


@bp.get('/about')
@bp.get('/about.html')
def about(): return r._render_about_page()


@bp.get('/robot')
@bp.get('/robot.html')
def robots(): return r._render_robot_page()


@bp.get('/season')
@bp.get('/season.html')
def season():
    if request.args.get('season') and not store.season(request.args['season'], False): abort(404)
    return r._render_season_page()


@bp.get('/blog')
@bp.get('/blog.html')
def blog():
    if request.host.split(':')[0].lower() == 'team.surfbots.org':
        return blog_editor()
    return r._render_blog()


def _paged_html(result):
    response = Response(result['html'], mimetype='text/html')
    response.headers['X-Total-Count'] = str(result['total'])
    response.headers['X-Next-Offset'] = '' if result['next_offset'] is None else str(result['next_offset'])
    return response


@bp.get('/api/blog/posts')
def blog_posts_page():
    return _paged_html(r.blog_page(request.args))


def _comment_rate_key():
    address = request.remote_addr or 'unknown'
    secret = str(current_app.config['SECRET_KEY']).encode('utf-8')
    return hmac.new(secret, address.encode('utf-8'), hashlib.sha256).hexdigest()


def _reserve_comment_slot():
    now = int(time.time())
    key = _comment_rate_key()
    with storage_lock():
        db = get_db()
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT window_started,attempts,last_attempt FROM blog_comment_limits WHERE ip_hash=?', (key,)).fetchone()
        if row and now - row['window_started'] < 3600:
            if row['attempts'] >= 5 or now - row['last_attempt'] < 20:
                db.rollback()
                return False
            db.execute('UPDATE blog_comment_limits SET attempts=attempts+1,last_attempt=? WHERE ip_hash=?', (now, key))
        else:
            db.execute('INSERT INTO blog_comment_limits(ip_hash,window_started,attempts,last_attempt) VALUES(?,?,1,?) ON CONFLICT(ip_hash) DO UPDATE SET window_started=excluded.window_started,attempts=1,last_attempt=excluded.last_attempt', (key, now, now))
        db.commit()
    return True


@bp.post('/blog/comment')
def submit_blog_comment():
    post_id = request.form.get('post_id', '').strip()
    display_name = re.sub(r'\s+', ' ', request.form.get('name', '').strip())
    body = re.sub(r'\r\n?', '\n', request.form.get('comment', '')).strip()
    if request.form.get('website', '').strip():
        return redirect('/blog')
    if len(display_name) > 60 or len(body) < 2 or len(body) > 1200:
        flash('Enter a name up to 60 characters and a comment between 2 and 1,200 characters.')
        return redirect('/blog')
    post = get_db().execute("SELECT id FROM posts WHERE id=? AND status='published'", (post_id,)).fetchone()
    if not post:
        abort(404)
    if not _reserve_comment_slot():
        flash('Please wait before submitting another comment. The per-address limit is five attempts per hour.')
        return redirect('/blog#post-' + re.sub(r'[^a-zA-Z0-9_-]', '', post_id))
    if not display_name:
        display_name = 'Anonymous'
    with storage_lock():
        get_db().execute('INSERT INTO blog_comments(id,post_id,display_name,body,created_at,status) VALUES(?,?,?,?,?,?)',
                         (uuid.uuid4().hex, post_id, display_name, body, datetime.now(timezone.utc).isoformat(timespec='seconds'), 'approved'))
    flash('Your comment is now posted.', 'blog-comment')
    return redirect('/blog#post-' + re.sub(r'[^a-zA-Z0-9_-]', '', post_id))


@bp.post('/manage-blog-comment')
@auth.member_required
def manage_blog_comment():
    comment_id = request.form.get('id', '')
    action = request.form.get('action', '')
    if action == 'delete' and not auth.has_full_member_access(g.user):
        abort(403, 'Only the five designated website editors can delete blog comments.')
    row = get_db().execute(
        'SELECT c.post_id,c.status,c.display_name,p.title AS post_title FROM blog_comments c '
        'LEFT JOIN posts p ON p.id=c.post_id WHERE c.id=?', (comment_id,),
    ).fetchone()
    if not row:
        abort(404)
    if action in {'reply', 'edit_reply'}:
        body = re.sub(r'\r\n?', '\n', request.form.get('reply', '')).strip()
        if len(body) < 2 or len(body) > 1200:
            flash('Replies must be between 2 and 1,200 characters.')
            return redirect('/blog/edit#blog-comments')
        if action == 'reply':
            get_db().execute(
                'INSERT INTO blog_comment_replies(id,comment_id,body,created_by,created_at) VALUES(?,?,?,?,?)',
                (uuid.uuid4().hex, comment_id, body, str(g.user.get('email', 'member')), datetime.now(timezone.utc).isoformat(timespec='seconds')),
            )
            activity.record('blog_comment_replied', row['post_title'] or 'Blog post',
                            f'Reply to {row["display_name"]}: {body}')
            flash('Your reply was posted to the blog.', 'blog-comment')
        else:
            reply_id = request.form.get('reply_id', '')
            existing = get_db().execute(
                'SELECT id FROM blog_comment_replies WHERE id=? AND comment_id=?',
                (reply_id, comment_id),
            ).fetchone()
            if not existing:
                abort(404)
            updated_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
            get_db().execute(
                'UPDATE blog_comment_replies SET body=?,updated_at=? WHERE id=?',
                (body, updated_at, reply_id),
            )
            activity.record('blog_comment_reply_edited', row['post_title'] or 'Blog post',
                            f'Edited reply to {row["display_name"]}: {body}')
            flash('Your reply was updated.', 'blog-comment')
    elif action == 'delete':
        get_db().execute('DELETE FROM blog_comments WHERE id=?', (comment_id,))
        activity.record('blog_comment_deleted', row['post_title'] or 'Blog post',
                        f'Comment by {row["display_name"]}.')
        flash('Comment deleted.', 'blog-comment')
    else:
        abort(400)
    return redirect('/blog/edit#blog-comments')


@bp.get('/blog/comment/delete')
@auth.member_required
def confirm_blog_comment_delete():
    comment_id = request.args.get('id', '')
    comment = get_db().execute(
        'SELECT c.id,c.display_name,c.body,c.created_at,p.title AS post_title '
        'FROM blog_comments c LEFT JOIN posts p ON p.id=c.post_id WHERE c.id=?',
        (comment_id,),
    ).fetchone()
    if not comment:
        abort(404)
    return render_template('blog-comment-delete.html', comment=dict(comment))


@bp.get('/blog/edit')
@bp.get('/blog/edit.html')
@auth.member_required
def blog_editor():
    return r._render_editor(request.args.get('edit', ''), message='Post saved.' if request.args.get('status') else '',
                            can_delete_comments=auth.has_full_member_access(g.user))


@bp.get('/home/edit')
@auth.member_required
def home_editor():
    return draft_controls(r._render_home_editor(message='Changes saved.' if request.args.get('status') else ''), 'home')


@bp.get('/about/edit')
@auth.member_required
def about_editor():
    return draft_controls(r._render_about_editor(message='Changes saved.' if request.args.get('status') else ''), 'about')


def draft_controls(html, slug):
    controls = f'<div class="cms-actions"><button type="submit" name="intent" value="draft">Save draft</button><a class="editor-button" href="/preview/{slug}" target="_blank">Preview saved draft</a></div>'
    return re.sub(r'(<form\b[^>]*action="/save-[^"]+"[^>]*>)([\s\S]*?)(</form>)', lambda m:m[1]+m[2]+controls+m[3], html, count=1)


@bp.get('/preview/<slug>')
@auth.member_required
def preview(slug):
    renderers={'home':r._render_home_page,'about':r._render_about_page,'season':r._render_season_page,'blog':r._render_blog,'robot':r._render_robot_page}
    if slug in renderers: return renderers[slug]()
    if slug == 'outreach': return render_outreach(store.page('outreach', True))
    if slug=='ai': return render_template('AI.html',ai=store.page('ai',True))
    if slug not in {'outreach','team','ai','blog','robot'}: abort(404)
    return render_template('content-page.html', page=store.page(slug, True), member_page=slug=='team')


@bp.get('/robot/edit')
@bp.get('/robot/add')
@auth.member_required
def robot_editor():
    return r._render_robot_editor(request.args.get('edit',''), message='Robot saved.' if request.args.get('status') else '')


@bp.get('/season/edit')
@auth.member_required
def season_editor():
    seasons = [dict(row) for row in get_db().execute('SELECT id,label FROM seasons ORDER BY label DESC')]
    ident = request.args.get('season_id') or store.setting('active_season')
    if not store.season(ident): abort(404)
    controls = render_template('season-controls.html', seasons=seasons, selected=ident, active=store.setting('active_season'))
    html = r._render_season_editor(message='Changes saved.' if request.args.get('status') else '')
    html = re.sub(r'(<form\b[^>]*action="/save-season"[^>]*>)', lambda m:controls+m[0]+f'<input type="hidden" name="season_id" value="{r._escape(ident)}">', html, count=1)
    return draft_controls(html,'season?season_id='+ident)


@bp.post('/seasons/manage')
@auth.member_required
def manage_seasons():
    if request.form.get('action') == 'activate':
        ident = request.form.get('id')
        if not store.season(ident, False): abort(404)
        store.set_setting('active_season',ident)
        activity.record('season_activated', store.season(ident, False).get('season_full', ident))
    elif request.form.get('action') == 'create':
        label=request.form.get('label','').strip()
        if not label or len(label)>24: raise ValueError('Enter a season label of up to 24 characters.')
        value=store.season(draft=False) if request.form.get('copy') else {'process_entries':[],'competition_records':[]}
        value.update(season_short=label, season_full=label, hero_title=label+' Season')
        ident=store.save_season(value,uuid.uuid4().hex)
        activity.record('season_created', label)
    else: abort(400)
    return redirect('/season/edit?season_id='+ident)


@bp.get('/resources')
def resources():
    return render_template('resources.html')


@bp.get('/live-media')
def live_media():
    event = showcase.broadcast()
    return render_template('live-media.html', event=event, gallery=showcase.photos(store.records('robots')),
                           registered=session.get('viewer_until', 0) > time.time(),
                           reminder=reminders.preferences(event),
                           reminder_status=session.pop('reminder_status', ''),
                           prompt=session.pop('reminder_prompt', False),
                           google_calendar=reminders.google_calendar(event),
                           google_calendar_zh=reminders.google_calendar(event, True))


@bp.route('/live-media/register', methods=['GET', 'POST'])
def register_viewer():
    """Verify a viewer independently of team membership and mailing preferences."""
    client_id = current_app.config.get('GOOGLE_CLIENT_ID')
    if not client_id:
        return render_template('error.html', title='Registration unavailable',
                               message='Google sign-in is currently unavailable. Please try later.'), 503
    if request.method == 'GET':
        nonce = secrets.token_urlsafe(32)
        session['viewer_reminders'] = request.args.get('reminders') == '1'
        session['viewer_nonce'] = nonce
        session['viewer_deadline'] = time.time() + 600
        return render_template('viewer-registration.html', nonce=nonce, event=showcase.broadcast())

    nonce = session.pop('viewer_nonce', None)
    deadline = session.pop('viewer_deadline', 0)
    credential = request.form.get('credential', '')
    if not nonce or deadline <= time.time() or not 0 < len(credential) <= 8192:
        abort(400, 'Please reopen livestream registration and try again.')
    from google.auth.transport.requests import Request as GoogleRequest
    from google.auth.exceptions import GoogleAuthError
    from google.oauth2 import id_token
    from requests.exceptions import RequestException
    try:
        claims = id_token.verify_oauth2_token(credential, GoogleRequest(), client_id)
    except (ValueError, GoogleAuthError, RequestException):
        abort(401, 'Google sign-in failed. Please restart livestream registration.')
    if (not claims.get('sub') or not claims.get('email') or claims.get('email_verified') is not True
            or not hmac.compare_digest(str(claims.get('nonce', '')).encode(), nonce.encode())):
        abort(403, 'Google could not verify this viewer. Please restart registration.')
    reminders.viewer_login(claims)
    session['viewer_until'] = time.time() + 8 * 3600
    return redirect('/live-media#reminders' if session.pop('viewer_reminders', False) else '/live-media#streams', code=303)


@bp.post('/live-media/sign-out')
def end_viewer_session():
    for key in ('viewer_nonce', 'viewer_deadline', 'viewer_until', 'viewer_id', 'viewer_contact',
                'reminder_prompt', 'reminder_status', 'viewer_reminders'):
        session.pop(key, None)
    return redirect('/live-media#streams', code=303)


@bp.get('/sponsors')
def sponsors():
    return render_template('sponsors.html')


def render_outreach(page):
    from .content import outreach_layout
    if page and outreach_layout(page) == 'custom':
        return render_template('content-page.html', page=page, member_page=False)
    from . import workshops
    return render_template('outreach.html', outreach_programs=True, outreach_hours=showcase.outreach_hours(), workshop_events=workshops.events(), calendar_events=workshops.public_events())


@bp.get('/outreach')
@bp.get('/outreach.html')
def outreach():
    page = store.page('outreach', False) if store.setting('outreach_cms_published', False) else None
    return render_outreach(page)


@bp.get('/team')
@bp.get('/team.html')
@bp.get('/members')
@bp.get('/members.html')
def members():
    if not g.user:
        if g.workshop_user: return redirect('/workshops/account')
        return login_page()
    page = store.page('team')
    if not auth.has_full_member_access(g.user):
        basic_sections = {'materials request form', 'parts spreadsheet', 'blog editor', 'edit blog posts', 'outreach responses', 'whiteboard'}
        page = dict(page)
        page['blocks'] = [block for block in page.get('blocks', [])
                          if str(block.get('title', '')).strip().casefold() in basic_sections
                          or '/blog/edit' in str(block.get('body', ''))]
    return render_template('content-page.html', page=page, member_page=True)


@bp.get('/team/outreach')
@auth.member_required
def member_outreach():
    return render_template('member-outreach.html')


@bp.get('/team-todo')
@auth.member_required
def team_todo():
    rows = [dict(row) for row in get_db().execute(
        'SELECT id,task,created_by,created_at,completed,completed_by,completed_at '
        'FROM team_todos ORDER BY completed ASC,COALESCE(completed_at,created_at) DESC,id DESC'
    )]
    for row in rows:
        row['created_display'] = r._display_timestamp(row['created_at'])
        row['completed_display'] = r._display_timestamp(row['completed_at']) if row['completed_at'] else ''
    return render_template(
        'team-todo.html',
        active_tasks=[row for row in rows if not row['completed']],
        completed_tasks=[row for row in rows if row['completed']],
    )


@bp.post('/team-todo/add')
@auth.member_required
def team_todo_add():
    task = re.sub(r'\s+', ' ', request.form.get('task', '')).strip()
    if not task or len(task) > 300:
        flash('Enter a to-do item with 1 to 300 characters.')
        return redirect('/team-todo')
    ident = uuid.uuid4().hex
    created_at = datetime.now(timezone.utc).isoformat(timespec='seconds')
    get_db().execute(
        'INSERT INTO team_todos(id,task,created_by,created_at) VALUES(?,?,?,?)',
        (ident, task, str(g.user.get('email', 'team member')), created_at),
    )
    activity.record('team_todo_added', task)
    flash('To-do item added.')
    return redirect('/team-todo')


@bp.post('/team-todo/toggle')
@auth.member_required
def team_todo_toggle():
    ident = request.form.get('id', '')
    row = get_db().execute('SELECT id,task,completed FROM team_todos WHERE id=?', (ident,)).fetchone()
    if not row:
        abort(404)
    completed = not bool(row['completed'])
    timestamp = datetime.now(timezone.utc).isoformat(timespec='seconds') if completed else None
    actor = str(g.user.get('email', 'team member')) if completed else None
    get_db().execute(
        'UPDATE team_todos SET completed=?,completed_by=?,completed_at=? WHERE id=?',
        (int(completed), actor, timestamp, ident),
    )
    activity.record('team_todo_completed' if completed else 'team_todo_reopened', row['task'])
    flash('To-do item checked off.' if completed else 'To-do item reopened.')
    return redirect('/team-todo')


@bp.get('/member-activity')
@auth.member_required
def member_activity():
    if not auth.has_full_member_access(g.user):
        abort(403, 'This activity page is limited to the five designated website editors.')
    return render_template('member-activity.html', events=activity.recent())


def login_page(error=''):
    nonce = secrets.token_urlsafe(32)
    desktop = request.cookies.get('surf_chat_desktop') == '1'
    html = render_template('members-login.html', google_nonce=nonce,
                           surf_chat_desktop=desktop, surf_chat_native='SurfChatDesktop/' in request.user_agent.string,
                           hide_navigation=desktop).replace(
        '<!-- LOGIN_ERROR -->',
        '<p class="member-login-error" role="alert">'+r._escape(error)+'</p>' if error else '',
    )
    response = current_app.make_response(html)
    if current_app.config.get('GOOGLE_CLIENT_ID'):
        # GIS submits its credential from accounts.google.com via a cross-site POST.
        # A short-lived, host-only nonce cookie binds that credential to this login page.
        response.set_cookie('surf_google_nonce', nonce, max_age=300, secure=True,
                            httponly=True, samesite='None', path='/auth/google/callback')
    return response


@bp.post('/login')
def login():
    if auth.login_member(request.form.get('email',''), request.form.get('password',''), request.form.get('remember_device') == 'on'):
        return redirect('/team')
    from . import workshops
    if workshops.login(request.form.get('email',''), request.form.get('password',''), request.form.get('remember_device') == 'on'):
        return redirect('/team')
    return login_page('Email or password was incorrect. Please try again.'), 401


@bp.post('/auth/google/callback')
def google_callback():
    csrf_cookie = request.cookies.get('g_csrf_token', '')
    csrf_form = request.form.get('g_csrf_token', '')
    if not csrf_cookie or not csrf_form or not hmac.compare_digest(csrf_cookie, csrf_form):
        abort(400, 'Google sign-in could not verify this request. Please try again.')

    client_id = current_app.config.get('GOOGLE_CLIENT_ID', '')
    credential = request.form.get('credential', '')
    nonce = request.cookies.get('surf_google_nonce', '')
    if not client_id or not credential or not nonce:
        return render_template('error.html', title='Google sign-in unavailable', message='Google sign-in could not be verified. Please return to the member sign-in page and try again.'), 403
    try:
        from google.auth.transport.requests import Request as GoogleRequest
        from google.oauth2 import id_token
        claims = id_token.verify_oauth2_token(credential, GoogleRequest(), client_id)
    except Exception:
        current_app.logger.exception('Google sign-in credential validation failed')
        return login_page('Google sign-in could not be verified. Please try again.'), 401
    verified_email = claims.get('email_verified') is True or str(claims.get('email_verified', '')).lower() == 'true'
    email = str(claims.get('email', '')).strip().lower()
    if not verified_email or not email or not nonce or not hmac.compare_digest(str(claims.get('nonce', '')), nonce):
        return render_template('error.html', title='Forbidden', message='Google could not verify this member account.'), 403
    email_hash = hashlib.sha256(email.encode('utf-8')).hexdigest()
    user = get_db().execute('SELECT * FROM users WHERE lower(email)=? OR email_hash=?', (email, email_hash)).fetchone()
    if not user:
        account = get_db().execute('SELECT * FROM workshop_accounts WHERE email_hash=?', (email_hash,)).fetchone()
        if account and not request.cookies.get('surf_desktop_google'):
            session.clear()
            session.permanent = True
            session['workshop_user_id'] = account['id']
            session['workshop_user_version'] = account['session_version']
            session['auth_method'] = 'google'
            if request.cookies.get('surf_remember_device') == '1':
                session['remember_device'] = True
            return redirect('/team')
    if not user or user['disabled']:
        return render_template('error.html', title='Forbidden', message='This Google account is not registered as a Surf Robotics member.'), 403
    from .desktop_auth import verified_google_request
    desktop_request = verified_google_request(nonce)
    session.clear()
    session.permanent = True
    session['user_id'] = user['id']
    session['user_version'] = user['session_version']
    session['auth_method'] = 'google'
    if desktop_request:
        session['desktop_google_verified'] = desktop_request
        return redirect('/auth/desktop/approve/' + desktop_request)
    if request.cookies.get('surf_remember_device') == '1':
        session['remember_device'] = True
    return redirect('/team')


@bp.post('/logout')
def logout():
    session.clear()
    return redirect('/team')


@bp.get('/api/member-session')
@auth.member_required
def member_session_status():
    return {'signed_in': True}


@bp.post('/change-password')
@auth.member_required
def change_member_password():
    current_password=request.form.get('current_password','')
    new_password=request.form.get('new_password','')
    confirm_password=request.form.get('confirm_password','')
    if not auth.password_matches(g.user['password_hash'], current_password):
        flash('Your current password was incorrect. The password was not changed.')
        return redirect('/change-password')
    if new_password != confirm_password:
        flash('The new passwords do not match. The password was not changed.')
        return redirect('/change-password')
    try:
        password_hash=auth.new_hash(new_password)
    except ValueError as error:
        flash(str(error))
        return redirect('/change-password')
    version=str(int(g.user['session_version'])+1)
    get_db().execute('UPDATE users SET password_hash=?,session_version=? WHERE id=?', (password_hash,version,g.user['id']))
    session['user_version']=version
    flash('Your password was updated. Other signed-in devices have been logged out.')
    return redirect('/team')


@bp.get('/change-password')
@auth.member_required
def change_password_page():
    return render_template('change-password.html')


@bp.get('/outreach/<kind>')
def outreach_form(kind):
    if kind not in r.FORMS: abort(404)
    return r._render_outreach_form(kind, success=request.args.get('sent')=='1')


@bp.post('/submit-outreach')
def submit_outreach():
    if request.content_length and request.content_length>32000: abort(413)
    values=request.form.to_dict(flat=False)
    kind=request.form.get('kind','')
    if kind not in r.FORMS: abort(400)
    if request.form.get('website'): return redirect('/outreach/'+kind+'?sent=1')
    try: answers=r._validate_outreach_response(kind,values)
    except ValueError as exc: return r._render_outreach_form(kind,values,error=str(exc)),400
    values=store.records('outreach_responses')
    values.insert(0,dict(id=uuid.uuid4().hex,kind=kind,submitted_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),answers=answers,questions=r.FORMS[kind]['questions']))
    store.save_records('outreach_responses',values)
    return redirect('/outreach/'+kind+'?sent=1')


@bp.get('/outreach-responses')
@bp.get('/outreach-responses.html')
@auth.member_required
def responses(): return r._render_outreach_responses(request.args.get('form','all'), request.args.get('deleted')=='1')


@bp.post('/delete-outreach-response')
@auth.member_required
def delete_response():
    ident=request.form.get('id','')
    response=store.record('outreach_responses',ident)
    if not response: abort(404)
    form_title=r.FORMS.get(response.get('kind'),{}).get('title','Outreach response')
    store.save_records('outreach_responses',[row for row in store.records('outreach_responses') if row['id']!=ident])
    activity.record('outreach_response_deleted', form_title)
    return redirect('/outreach-responses?deleted=1')


@bp.get('/materials')
@bp.get('/materials.html')
@auth.member_required
def spreadsheet():
    updated=request.args.get('updated','')
    notice=f'Updated status for {updated} requests.' if updated.isdigit() and int(updated)>0 else ('Spreadsheet updated.' if request.args.get('status') else '')
    return materials.render_sheet(notice, can_edit=auth.has_full_member_access(g.user))


@bp.get('/api/materials/requests')
@auth.member_required
def material_requests_page():
    return _paged_html(materials.materials_page(request.args, can_edit=auth.has_full_member_access(g.user)))


@bp.post('/update-materials-bulk')
@auth.member_required
def material_bulk_status():
    status=request.form.get('ordered','')
    selected=set(request.form.getlist('ids'))
    if status not in materials.ORDER_STATUS_OPTIONS or not selected:
        abort(400, 'Select at least one request and a valid order status.')
    values=store.records('materials')
    matches=[row for row in values if str(row.get('id','')) in selected]
    if len(matches)!=len(selected): abort(404)
    for row in matches: row['ordered']=status
    store.save_records('materials',values)
    activity.record('materials_bulk_updated', f'{len(matches)} requests', f'Order status set to {status}.')
    return redirect(f'/materials?updated={len(matches)}')


@bp.post('/api/materials/cell')
@auth.member_required
def material_cell_update():
    payload = request.get_json(silent=True) or {}
    if not isinstance(payload, dict):
        abort(400, 'Invalid cell update.')
    ident = str(payload.get('id', '')).strip()
    field = str(payload.get('field', '')).strip()
    value = str(payload.get('value', '')).replace('\r\n', '\n').replace('\r', '\n').strip()
    limits = {'email': 254, 'name': 120, 'vendor': 120, 'link': 2000, 'specifications': 1200,
              'quantity': 5, 'urgency': 80, 'usage': 240, 'comments': 2000, 'ordered': 20}
    if field not in limits:
        abort(400, 'This cell cannot be edited.')
    if len(value) > limits[field]:
        abort(400, 'This value is longer than the allowed limit.')
    if field in {'email', 'name', 'vendor', 'link', 'quantity', 'urgency', 'usage'} and not value:
        abort(400, 'This cell cannot be empty.')
    if field == 'email':
        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', value):
            abort(400, 'Enter a valid email address.')
    elif field == 'link':
        from urllib.parse import urlsplit
        parsed = urlsplit(value)
        if parsed.scheme != 'https' or not parsed.netloc:
            abort(400, 'Enter a valid HTTPS item link.')
    elif field == 'quantity':
        try:
            quantity = int(value)
        except ValueError:
            abort(400, 'Enter a whole-number quantity from 1 to 99,999.')
        if quantity < 1 or quantity > 99999:
            abort(400, 'Enter a whole-number quantity from 1 to 99,999.')
        value = str(quantity)
    elif field == 'ordered' and value not in materials.ORDER_STATUS_OPTIONS:
        abort(400, 'Choose a valid order status.')
    values = store.records('materials')
    selected_ids = payload.get('ids')
    if selected_ids is not None:
        if field != 'ordered' or not isinstance(selected_ids, list) or not selected_ids or len(selected_ids) > 500 or not all(isinstance(item, str) for item in selected_ids):
            abort(400, 'Select order-status cells to update together.')
        selected_ids = set(selected_ids)
        matches = [row for row in values if str(row.get('id', '')) in selected_ids]
        if len(matches) != len(selected_ids):
            abort(404, 'One or more materials requests no longer exist.')
        for row in matches:
            row['ordered'] = value
        store.save_records('materials', values)
        activity.record('materials_bulk_updated', f'{len(matches)} requests', f'Order status set to {value}.')
        return {'ok': True, 'value': value, 'ids': list(selected_ids)}
    target = next((row for row in values if str(row.get('id', '')) == ident), None)
    if not target:
        abort(404, 'Materials request not found.')
    target[field] = value
    store.save_records('materials', values)
    activity.record(
        'materials_status_updated' if field == 'ordered' else 'materials_updated',
        target.get('vendor') or target.get('name') or 'Parts request',
        f'Order status set to {value}.' if field == 'ordered' else '',
    )
    return {'ok': True, 'value': value}


@bp.get('/materials/request')
@auth.member_required
def material_request():
    return materials.render_form(success=request.args.get('sent')=='1', editing=False,
                                 default_email=g.user.get('email', ''))


@bp.get('/materials/edit')
@auth.member_required
def material_edit():
    value=store.record('materials',request.args.get('id',''))
    if not value: abort(404)
    return materials.render_form(row=value,editing=True)


@bp.get('/materials/export')
@auth.member_required
def material_export():
    return Response(materials.export_csv(),mimetype='text/csv',headers={'Content-Disposition':'attachment; filename=surf-robotics-parts.csv'})


@bp.post('/submit-material')
@bp.post('/update-material')
@bp.post('/update-material-status')
@bp.post('/delete-material')
@auth.member_required
def material_save():
    values=store.records('materials')
    ident=request.form.get('id','')
    target=next((row for row in values if row['id']==ident),None)
    new=request.path=='/submit-material'
    if not new and not target: abort(404)
    if request.path=='/delete-material': values.remove(target)
    elif request.path=='/update-material-status':
        status=request.form.get('ordered')
        if status not in materials.ORDER_STATUS_OPTIONS: raise ValueError('Choose a valid order status.')
        target['ordered']=status
    else:
        data,error=materials.validate_fields(request.form)
        if error: return materials.render_form(dict(request.form), error=error, editing=not new,
                                              default_email=g.user.get('email', '') if new else ''),400
        if new:
            data.update(id=uuid.uuid4().hex,created_at=datetime.now(timezone.utc).isoformat(timespec='seconds'),ordered='No')
            values.insert(0,data)
        else:
            status=request.form.get('ordered','No')
            if status not in materials.ORDER_STATUS_OPTIONS: raise ValueError('Choose a valid order status.')
            target.update(data,ordered=status)
    store.save_records('materials',values)
    target_name = (target or data).get('vendor') or (target or data).get('name') or 'Parts request'
    if request.path == '/delete-material':
        activity.record('materials_deleted', target_name)
    elif request.path == '/update-material-status':
        activity.record('materials_status_updated', target_name,
                        f"Order status set to {target['ordered']}.")
    elif new:
        activity.record('materials_requested', target_name)
    else:
        activity.record('materials_updated', target_name)
    return redirect('/materials/request?sent=1' if new else '/materials?status=saved')


@bp.get('/<path:legacy_path>')
def legacy_asset(legacy_path):
    if any(part.startswith('.') or '\\' in part for part in legacy_path.split('/')): abort(404)
    if '/' not in legacy_path and legacy_path.endswith(('.js','.css')):
        return send_from_directory(current_app.static_folder,legacy_path)
    row=get_db().execute('SELECT assets.* FROM asset_aliases JOIN assets ON assets.id=asset_aliases.asset_id WHERE url=?',('/'+legacy_path,)).fetchone()
    return serve_asset(row)
