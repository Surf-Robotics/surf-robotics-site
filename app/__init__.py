"""SURF Robotics Flask application factory."""
import hmac
import json
import os
import re
import secrets
from datetime import timedelta
from pathlib import Path
from urllib.parse import urlsplit
from flask import Flask, abort, current_app, g, render_template, request, session
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.exceptions import HTTPException
from . import auth, db, store

ROOT = Path(__file__).resolve().parent.parent


def create_app(config=None):
    app = Flask(__name__)
    app.url_map.strict_slashes = False
    app.url_map.redirect_defaults = False
    app.config.update(DATA_DIR=os.environ.get('SURF_DATA_DIR', str(ROOT / 'data')),
        MAX_CONTENT_LENGTH=101 * 1024 * 1024, MAX_MEDIA_BYTES=100 * 1024 * 1024,
        MAX_FORM_MEMORY_SIZE=1024 * 1024, MAX_FORM_PARTS=2000,
        SURF_PUBLIC_URL=os.environ.get('SURF_PUBLIC_URL', 'https://www.surfbots.org'),
        GOOGLE_CLIENT_ID=os.environ.get('GOOGLE_CLIENT_ID', ''),
        GOOGLE_REDIRECT_URI=os.environ.get('GOOGLE_REDIRECT_URI', 'https://www.surfbots.org/auth/google/callback'),
        SESSION_COOKIE_NAME='surf_session', SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=os.environ.get('SURF_COOKIE_SECURE') == '1',
        PERMANENT_SESSION_LIFETIME=timedelta(hours=8), SECRET_KEY=os.environ.get('SURF_SESSION_SECRET'))
    if config:
        app.config.update(config)
    app.session_interface = auth.MemberSessionInterface()
    directory = Path(app.config['DATA_DIR']).resolve()
    app.config.update(DATA_DIR=directory, DATABASE=directory / 'site.sqlite3')
    db.initialize(directory)
    with db.storage_lock(directory):
        path = directory / 'secrets.json'
        if path.exists():
            secret = json.loads(path.read_text(encoding='utf-8'))['session_secret']
        else:
            secret = secrets.token_hex(32)
            with path.open('x', encoding='utf-8') as target:
                json.dump({'session_secret': secret}, target)
            path.chmod(0o600)
        app.config['SECRET_KEY'] = app.config['SECRET_KEY'] or secret
    if os.environ.get('SURF_TRUST_PROXY') == '1':
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
    app.teardown_appcontext(db.close_db)

    @app.before_request
    def protect_request():
        auth.load_principals()
        if request.method in ('POST', 'PUT', 'PATCH', 'DELETE'):
            if request.endpoint == 'site.google_callback':
                return
            origin = request.headers.get('Origin')
            if origin and urlsplit(origin).netloc.lower() != request.host.lower():
                abort(403, 'Invalid request origin.')
            token = request.headers.get('X-CSRF-Token') or request.form.get('csrf_token', '')
            desktop_proof = request.endpoint in {'desktop_auth.start', 'desktop_auth.exchange'}
            if not desktop_proof and (not token or not hmac.compare_digest(str(token), str(session.get('csrf', '')))):
                abort(400, 'Your form expired. Reload the page and try again.')
            if request.endpoint in {'content.ai_request', 'admin_panel.create_archive', 'site.submit_blog_comment', 'site.register_viewer'}:
                return
            g.write_lock = db.storage_lock()
            g.write_lock.acquire()
            if request.endpoint in {'site.login', 'admin_panel.login', 'workshops.signup', 'workshops.password'} or (request.endpoint == 'admin_panel.legacy_accounts' and request.form.get('action') == 'admin_login'):
                auth.throttle_login()
            db.get_db().execute('BEGIN IMMEDIATE')
            auth.load_principals()

    @app.after_request
    def finish_response(response):
        connection = g.get('db')
        if connection and connection.in_transaction:
            if response.status_code < 400:
                connection.commit()
                g.write_committed = True
                for path in g.get('delete_after_commit', []):
                    path.unlink(missing_ok=True)
            else:
                connection.rollback()
        if response.mimetype == 'text/html' and not response.direct_passthrough:
            # Covers both Jinja forms and the migrated presentation helpers.
            token = auth.csrf_token()
            hidden = f'<input type="hidden" name="csrf_token" value="{token}">'
            body = response.get_data(as_text=True)
            body = re.sub(r'(<form\b[^>]*\bmethod=[\"\x27]post[\"\x27][^>]*>)', lambda m: m[0] + hidden, body, flags=re.I)
            body = page_editor.apply_layout(body)
            response.set_data(body)
        if request.endpoint == 'site.google_callback' and not any(
                cookie.startswith('surf_google_nonce=') for cookie in response.headers.getlist('Set-Cookie')):
            response.delete_cookie('surf_google_nonce', path='/auth/google/callback', secure=True,
                                  httponly=True, samesite='None')
        if request.endpoint == 'site.google_callback':
            response.delete_cookie('surf_remember_device', path='/auth/google/callback', secure=True, samesite='None')
            response.delete_cookie('surf_desktop_google', path='/auth/google/callback', secure=True, httponly=True, samesite='None')
        if request.path.startswith(('/api/', '/preview/', '/admin', '/auth/', '/live-media')) or request.path.startswith('/workshops/') or g.get('user') or g.get('workshop_user') or g.get('admin'):
            response.headers['Cache-Control'] = 'private, no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Referrer-Policy'] = 'same-origin'
        response.headers['X-Frame-Options'] = 'SAMEORIGIN'
        return response

    @app.teardown_request
    def finish_write(error=None):
        connection = g.get('db')
        if connection and connection.in_transaction:
            connection.rollback()
        if not g.get('write_committed'):
            for path in g.get('new_assets', []):
                path.unlink(missing_ok=True)
        lock = g.pop('write_lock', None)
        if lock:
            lock.release()

    @app.context_processor
    def layout_context():
        path = request.path.rstrip('/') or '/'
        if path == '/admin-password-setter' or path == '/admin' or path.startswith('/admin/'):
            return dict(navigation=[], active_nav='', csrf_token=auth.csrf_token,
                        footer={}, hide_navigation=True, whiteboard_page=False, page_meta={})
        from .content import site_navigation
        navigation = site_navigation()
        active_season = store.season(store.setting('active_season'), False)
        items = []
        for entry in navigation:
            if entry.get('visible', True) and entry.get('url', '').rstrip('/').lower() != '/ai':
                if entry.get('season_label'):
                    entry['label'] = active_season.get('season_short', 'Current') + ' Season'
                items.append(entry)
        member_page = '/edit' in path or path.startswith(('/materials','/preview','/outreach-responses','/whiteboard','/media-library','/site-editor','/member-activity','/scouting/groups','/team/outreach'))
        terms_prompt = bool(g.get('user')) and (
            path in {'/team', '/team.html', '/publish', '/delete-post', '/manage-blog-comment'}
            or path.startswith(('/materials', '/preview', '/outreach-responses', '/whiteboard',
                                '/media-library', '/site-editor', '/member-activity', '/edit',
                                '/blog/edit', '/pages/', '/team/edit', '/outreach/edit', '/ai/edit', '/team/outreach'))
        )
        active = '/team' if member_page else path.removesuffix('.html')
        return dict(navigation=items, active_nav=active, csrf_token=auth.csrf_token,
            google_login_enabled=bool(current_app.config.get('GOOGLE_CLIENT_ID')),
            google_client_id=current_app.config.get('GOOGLE_CLIENT_ID', ''),
            google_redirect_uri=current_app.config.get('GOOGLE_REDIRECT_URI', 'https://www.surfbots.org/auth/google/callback'),
            footer=store.setting('footer', {'brand':'SURF ROBOTICS','description':'FTC Team · Coastal California','copyright':'© Surf Robotics. The FIRST® Tech Challenge Logo is a trademark of FIRST®'}),
            hide_navigation=path == '/admin-password-setter' or path == '/admin' or path.startswith('/admin/'), whiteboard_page=path.removesuffix('.html') == '/whiteboard',
            terms_prompt=terms_prompt, terms_user_id=g.user.get('id') if terms_prompt else None,
            page_meta=store.page(path.strip('/').removesuffix('.html') or 'home'))

    @app.errorhandler(HTTPException)
    def http_error(error):
        if request.path.startswith('/api/') or request.endpoint in {'desktop_auth.start', 'desktop_auth.exchange'}:
            return {'error': error.description}, error.code
        g.page_editor_force = 'error'
        return render_template('error.html', title=str(error.code), message=error.description), error.code

    @app.errorhandler(ValueError)
    def invalid_value(error):
        if request.path.startswith('/api/'):
            return {'error': str(error)}, 400
        g.page_editor_force = 'error'
        return render_template('error.html', title='Could not save', message=str(error)), 400

    from . import routes, reminders, edit_actions, media, content, whiteboard, commands, admin, downloads, desktop_auth, scouting, workshops, page_editor
    page_editor.init_app(app)
    for blueprint in (routes.bp, reminders.bp, edit_actions.bp, media.bp, content.bp, whiteboard.bp, admin.bp, downloads.bp, desktop_auth.bp, scouting.bp, workshops.bp, page_editor.bp):
        app.register_blueprint(blueprint)
    commands.register(app)
    return app
