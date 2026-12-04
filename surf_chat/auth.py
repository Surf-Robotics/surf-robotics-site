"""Authenticate chat requests with the Surf website's Flask session interface."""

from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import secrets
import sqlite3
import sys
import threading
import time
from contextlib import closing, contextmanager
from datetime import timedelta
from pathlib import Path

from fastapi import HTTPException
from flask import Flask, session


class SurfSessionAuth:
    def __init__(self, root: Path, database=None, website_app=None):
        self.website = website_app
        configured = database or (website_app.config.get("DATABASE") if website_app else None) or os.environ.get("SURF_MEMBER_DB")
        if not configured and os.environ.get("SURF_DATA_DIR"):
            configured = Path(os.environ["SURF_DATA_DIR"]) / "site.sqlite3"
        self.path = Path(configured).expanduser().resolve() if configured else None
        if self.path is None:
            for name in ("surf-robotics-site testing", "surf-robotics-site-testing"):
                candidate = root.parent.parent / "FTC" / "Website" / name / "data" / "site.sqlite3"
                if candidate.is_file():
                    self.path = candidate.resolve()
                    break
        self.revoked = {}
        self.lock = threading.Lock()

    def _website(self):
        if self.website is None:
            reader = Flask("surf_chat_session_reader", static_folder=None)
            secret = os.environ.get("SURF_SESSION_SECRET")
            if not secret and self.path:
                try:
                    secret = json.loads((self.path.parent / "secrets.json").read_text(encoding="utf-8"))["session_secret"]
                except (OSError, ValueError, KeyError):
                    pass
            if not secret:
                raise HTTPException(503, "Connect the Surf website session before using chat.")
            reader.config.update(SECRET_KEY=secret, SESSION_COOKIE_NAME="surf_session",
                                 SESSION_COOKIE_SECURE=os.environ.get("SURF_COOKIE_SECURE") == "1",
                                 SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_HTTPONLY=True,
                                 PERMANENT_SESSION_LIFETIME=timedelta(hours=8))
            from app.auth import MemberSessionInterface
            reader.session_interface = MemberSessionInterface()
            self.website = reader
        return self.website

    def _find(self, column, value):
        if column not in ("id",):
            raise ValueError("Unsupported member lookup.")
        if not self.path:
            raise HTTPException(503, "The Surf member database is not configured.")
        try:
            with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
                db.row_factory = sqlite3.Row
                row = db.execute("SELECT id, email, session_version, disabled FROM users WHERE id = ?", (value,)).fetchone()
                return dict(row) if row else None
        except (sqlite3.Error, OSError, ValueError):
            raise HTTPException(503, "The Surf member service is temporarily unavailable.") from None

    def enabled_members(self):
        if not self.path:
            raise HTTPException(503, 'The Surf member database is not configured.')
        try:
            with closing(sqlite3.connect(self.path.as_uri() + '?mode=ro', uri=True, timeout=3)) as db:
                db.row_factory = sqlite3.Row
                return [dict(row) for row in db.execute('SELECT id,email,session_version,disabled FROM users WHERE disabled=0 ORDER BY id')]
        except (sqlite3.Error, OSError):
            raise HTTPException(503, 'The Surf member service is temporarily unavailable.') from None

    @contextmanager
    def context(self, connection):
        website = self._website()
        scheme = "https" if connection.url.scheme in ("https", "wss") else "http"
        environ = {"REQUEST_METHOD": getattr(connection, "method", "GET"), "SCRIPT_NAME": "",
                   "PATH_INFO": connection.url.path, "QUERY_STRING": "", "SERVER_NAME": "localhost",
                   "SERVER_PORT": "443" if scheme == "https" else "80", "SERVER_PROTOCOL": "HTTP/1.1",
                   "HTTP_HOST": connection.headers.get("host", "localhost"),
                   "HTTP_COOKIE": connection.headers.get("cookie", ""), "wsgi.url_scheme": scheme,
                   "wsgi.version": (1, 0), "wsgi.input": io.BytesIO(), "wsgi.errors": sys.stderr,
                   "wsgi.multithread": True, "wsgi.multiprocess": False, "wsgi.run_once": False}
        with website.request_context(environ):
            yield website

    @staticmethod
    def fingerprint(values):
        principal = f"member:{values.get('user_id')}:{values.get('user_version')}" if values.get("user_id") else f"admin:{values.get('admin_version')}"
        return hashlib.sha256(f"{principal}:{values.get('csrf', '')}".encode()).hexdigest()

    def revoke(self, fingerprint):
        with self.lock:
            self.revoked[fingerprint] = time.time() + max(timedelta(days=14).total_seconds(), self._website().permanent_session_lifetime.total_seconds())

    def _is_revoked(self, fingerprint):
        with self.lock:
            self.revoked = {key: expiry for key, expiry in self.revoked.items() if expiry > time.time()}
            return fingerprint in self.revoked

    @staticmethod
    def _save(website, response):
        flask_response = website.response_class()
        website.session_interface.save_session(website, session, flask_response)
        for cookie in flask_response.headers.getlist("Set-Cookie"):
            response.headers.append("Set-Cookie", cookie)
        response.headers["Vary"] = "Cookie"

    def read(self, connection, response=None, *, admin=False):
        with self.context(connection) as website:
            if self._is_revoked(self.fingerprint(session)):
                raise HTTPException(401, "Sign in to Surf Robotics to continue.")
            if admin:
                if "admin_version" not in session:
                    raise HTTPException(401, "Sign in to the Surf website administrator console.")
                try:
                    with closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True, timeout=3)) as db:
                        row = db.execute("SELECT session_version FROM administrators WHERE id = 1").fetchone()
                    if not row or str(row[0]) != str(session["admin_version"]):
                        raise HTTPException(401, "Your Surf administrator session expired.")
                except (sqlite3.Error, AttributeError):
                    raise HTTPException(503, "The Surf administrator service is temporarily unavailable.") from None
                member = None
            else:
                ident = session.get("user_id")
                if not isinstance(ident, str) or not ident:
                    raise HTTPException(401, "Sign in to Surf Robotics to open the member chat.")
                member = self._find("id", ident)
                if not member or member["disabled"] or str(member["session_version"]) != str(session.get("user_version")):
                    raise HTTPException(401, "Your Surf membership session expired or is no longer enabled. Sign in on the website again.")
            token = session.get("csrf", "")
            if response is not None:
                if not isinstance(token, str) or not token:
                    token = secrets.token_urlsafe(32)
                    session["csrf"] = token
                if getattr(connection, "method", "GET") in ("POST", "PUT", "PATCH", "DELETE"):
                    supplied = connection.headers.get("x-csrf-token", "")
                    if not supplied or not hmac.compare_digest(supplied.encode("utf-8"), token.encode("utf-8")):
                        raise HTTPException(403, "Your form expired. Please try again.", headers={"X-Chat-CSRF-Refresh": "1"})
                self._save(website, response)
            return {"member": member, "csrf_token": token, "fingerprint": self.fingerprint(session)}

    def logout(self, connection, response):
        with self.context(connection) as website:
            self.revoke(self.fingerprint(session))
            session.clear()
            self._save(website, response)

    def health(self):
        self._website()
        self._find("id", "__chat_health_probe__")
