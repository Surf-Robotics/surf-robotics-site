"""Mount chat beside the existing Flask website, keeping its authentication."""

from a2wsgi import WSGIMiddleware
from flask import g, redirect, request, session
from jinja2 import ChoiceLoader, FileSystemLoader
from pathlib import Path

from .server import create_app


def attach_chat(website_app, *, base_path="/chat", data_dir=None):
    if not base_path.rstrip("/"):
        raise ValueError("Mount chat at a subpath such as /chat to preserve the website homepage.")
    base_path = base_path.rstrip("/")
    website_app.jinja_loader = ChoiceLoader([website_app.jinja_loader, FileSystemLoader(Path(__file__).parent / 'templates')])
    app = create_app(data_dir=data_dir, base_path=base_path, website_app=website_app)
    auth = app.state.membership

    @website_app.context_processor
    def member_chat_link():
        return {'member_chat_url': base_path + '/'}

    @website_app.before_request
    def remember_chat_session():
        if session.get("user_id") or "admin_version" in session:
            request.environ["surf_chat_previous_session"] = auth.fingerprint(session)
        if (request.method == 'GET' and request.cookies.get('surf_chat_desktop') == '1' and g.get('user')
                and request.path.rstrip('/') in ('/team', '/team.html', '/members', '/members.html')):
            return redirect(base_path + '/?desktop=1', code=303)

    @website_app.after_request
    def finish_chat_navigation(response):
        previous = request.environ.get("surf_chat_previous_session")
        if previous and response.status_code < 400 and previous != auth.fingerprint(session):
            auth.revoke(previous)
        if (request.path.rstrip("/") in ("/team", "/team.html", "/members", "/members.html")
                and request.cookies.get("surf_chat_return") == "1" and g.get("user") and response.status_code == 200):
            response = redirect(base_path.rstrip("/") + "/", code=303)
            response.delete_cookie("surf_chat_return", path="/")
        return response

    app.mount("/", WSGIMiddleware(website_app))
    app.state.website = website_app
    return app
