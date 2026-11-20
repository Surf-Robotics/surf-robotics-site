#!/usr/bin/env python3
"""Local, server-rendered blog and members area for the Surf Robotics site.

Run with: python localhost.py
Then open: http://127.0.0.1:8000

This folder contains an imported copy of the original site. It owns the
dynamic blog template, member sessions, and published posts.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html
import http.cookies
import json
import mimetypes
import os
import re
import secrets
import threading
import time
import uuid
from datetime import date, datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

from outreach_forms import FORMS, RESPONSE_NOTE


LOCAL_DIR = Path(__file__).resolve().parent
SITE_DIR = LOCAL_DIR
BLOG_TEMPLATE = LOCAL_DIR / "blog.html"
EDITOR_TEMPLATE = LOCAL_DIR / "blog-editor.html"
OUTREACH_FORM_TEMPLATE = LOCAL_DIR / "outreach-form.html"
OUTREACH_RESPONSES_TEMPLATE = LOCAL_DIR / "outreach-responses.html"
OUTREACH_RESPONSES_FILE = LOCAL_DIR / ".private" / "outreach_responses.json"
TEAM_PAGE = LOCAL_DIR / "team.html"
MEMBERS_LOGIN_TEMPLATE = LOCAL_DIR / "members-login.html"
POSTS_FILE = LOCAL_DIR / "blog_posts.json"
HOST = "127.0.0.1"
PORT = 8000
SESSION_COOKIE = "surf_members_session"
SESSION_SECONDS = 8 * 60 * 60
MAX_FORM_BYTES = 1_000_000
MAX_OUTREACH_FORM_BYTES = 32_000
MAX_UPLOAD_BYTES = 100 * 1024 * 1024
UPLOAD_DIR = LOCAL_DIR / "uploads"
ALLOWED_UPLOAD_TYPES = {
    "image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif",
    "image/webp": ".webp", "video/mp4": ".mp4", "video/webm": ".webm",
    "video/quicktime": ".mov",
}
DATA_LOCK = threading.RLock()

# These are the hashes used by the existing members page. The password itself
# is never sent to the browser. You can override the password hash with the
# SURF_MEMBERS_PASSWORD_HASH environment variable if you later change it.
ALLOWED_EMAIL_HASHES = {
    "182e0fb217b22c707b6456fb23ce0e64ed0d4389b811662c4d1b7d6a878914ef",
    "4bf5af36ef1d23b423464bf7fd31f1e1c577b42509cec137bf2f0d2fcb52276a",
    "36e6186286dce05c2d756c8336ff3042a801d3f59612852a892ae41c8e3996ca",
    "930f45bf13543b915ba541e9a95702dd6be2deed7855ff91803e34aaf38db380",
    "591340780483af17f776a8ad144ea4c6401094d46146645e8ed40bab62d8f2e0",
    "78593585a487ee999a6b16a1ad0eb93f4a1f4adc7f7b1e13ef2cbe0583b4dbca",
    "7efad1ae41a4f4fceccf04fea25a334fd52928dbc4f49ce4b9f3575ea1cb6e62",
    "b373e9de9afc949ed34da291f28fbd2b707ef9c10aaa93cf0159ffc8d81caf11",
    "e98ef5b2ebdbb256e1ef5e0a9c1330177f78dc259a6faaa62a7c3ad4d29d09b1",
    "cb947ffc2306b6720e65d1dfd9df5e6a7cca2bd34c8ede0a7c0bf39d3dab4afc",
    "94983c5c89f8003b1b6be31b90b87fab9e128f866d54a4f4c126849b5e6a3efd",
    "eec533a29c419bdb60fb9e0a0c91b7d6ba7f95cc40de3a9c86e0885003a7fbc9",
    "171da284693be27cea022af08d357945277ca3188625d759eb636e07b5f05235",
    "343e3d35fa7e64f0508193bd61eca644923a37ef3390b7926c1f5d55db9443ca",
    "4671918a3ea4d9272548fb80a21a8a0e95a249ac8591920e45942f73b5ae05d1",
}
PASSWORD_HASH = os.environ.get(
    "SURF_MEMBERS_PASSWORD_HASH",
    "f47c4b720cd560809b27592e4933f897170e7cfe999a3f80d04c7b2887aa8843",
).strip().lower()
# Add lists of hashed email pairs here
PASSWORD_HASH_BY_EMAIL = {
    "171da284693be27cea022af08d357945277ca3188625d759eb636e07b5f05235":
        "a634e6f8005651508e023cf6b124f6bdcaefd7ca0cc17a319eb1955294d55d81",
}
SESSION_SECRET = os.environ.get("SURF_SESSION_SECRET", "").encode("utf-8")
if not SESSION_SECRET:
    SESSION_SECRET = secrets.token_bytes(32)


def _escape(value: str) -> str:
    return html.escape(value, quote=True)


def _display_date(iso_date: str) -> str:
    parsed = date.fromisoformat(iso_date)
    return parsed.strftime("%A, %B %d, %Y").replace(" 0", " ")


def _load_posts() -> list[dict]:
    with DATA_LOCK:
        if not POSTS_FILE.exists():
            return []
        with POSTS_FILE.open("r", encoding="utf-8") as data_file:
            data = json.load(data_file)
        if not isinstance(data, list):
            raise ValueError("blog_posts.json must contain a list of posts")
        return [post for post in data if isinstance(post, dict)]


def _save_posts(posts: list[dict]) -> None:
    with DATA_LOCK:
        temporary_file = POSTS_FILE.with_suffix(".json.tmp")
        temporary_file.write_text(
            json.dumps(posts, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(temporary_file, POSTS_FILE)


def _paragraphs(text: str) -> str:
    blocks = [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]
    return "\n".join(
        f"<p>{_escape(block).replace(chr(10), '<br>')}</p>" for block in blocks
    )


def _render_post(post: dict) -> str:
    title = _escape(str(post.get("title", "")))
    category = _escape(str(post.get("category", "Team News")))
    category_value = category.lower()
    theme = post.get("theme", "card-sand")
    if theme not in {"card-sand", "card-teal"}:
        theme = "card-sand"
    iso_date = str(post.get("date", ""))
    try:
        display_date = _escape(_display_date(iso_date)) if iso_date else ""
    except ValueError:
        iso_date = ""
        display_date = ""
    date_html = f'<time datetime="{_escape(iso_date)}">{display_date}</time>' if iso_date else ""
    excerpt = _escape(str(post.get("excerpt", ""))).replace("\n", "<br>")
    body = str(post.get("body", ""))
    post_id = re.sub(r"[^a-zA-Z0-9_-]", "", str(post.get("id", ""))) or uuid.uuid4().hex
    heading_id = f"post-{post_id}"

    details = ""
    if body.strip():
        details = f"""
            <details class="blog-details">
              <summary>
                <span class="label-open">Read more</span>
                <span class="label-close">Read less</span>
              </summary>
              {_paragraphs(body)}
            </details>"""

    media_html = ""
    for media in post.get("media", []):
        if not isinstance(media, dict):
            continue
        media_url = str(media.get("url", ""))
        media_type = str(media.get("type", ""))
        media_name = _escape(str(media.get("name", "Uploaded media")))
        local_name = unquote(media_url.removeprefix("/"))
        stored_upload = re.fullmatch(r"/uploads/[a-f0-9]{32}\.(?:jpg|png|gif|webp|mp4|webm|mov)", media_url)
        legacy_asset = media_url.startswith("/") and local_name == Path(local_name).name and (SITE_DIR / local_name).is_file() and (SITE_DIR / local_name).suffix.lower() in ALLOWED_UPLOAD_TYPES.values()
        if not (stored_upload or legacy_asset):
            continue
        media_url = _escape(media_url)
        if media_type.startswith("video/"):
            media_html += f'<video class="blog-media" controls preload="metadata"><source src="{media_url}" type="{_escape(media_type)}">{media_name}</video>'
        elif media_type.startswith("image/"):
            media_html += f'<img class="blog-media" src="{media_url}" alt="{media_name}" loading="lazy">'
    if media_html:
        media_html = f'<div class="blog-media-grid">{media_html}</div>'
    links_html = "".join(
        f'<a class="btn btn-primary" href="{_escape(str(link["url"]))}" target="_blank" rel="noopener noreferrer">{_escape(str(link["label"]))}</a>'
        for link in post.get("links", [])
        if isinstance(link, dict) and str(link.get("url", "")).startswith("https://")
    )
    if links_html:
        links_html = f'<div class="blog-actions">{links_html}</div>'

    return f"""
          <article class="card {theme} blog-card" aria-labelledby="{heading_id}">
            <div class="blog-meta">
              <span class="blog-category" data-category="{_escape(category_value)}">{category}</span>
              {date_html}
            </div>
            <h3 id="{heading_id}">{title}</h3>
            <p>{excerpt}</p>
            {media_html}
            {details}
            {links_html}
          </article>
"""


def _render_blog() -> bytes:
    template = BLOG_TEMPLATE.read_text(encoding="utf-8")
    marker = "<!-- DYNAMIC_POSTS -->"
    if marker not in template:
        raise RuntimeError("The dynamic post marker is missing from blog.html")

    posts = _load_posts()
    new_cards = "".join(_render_post(post) for post in posts)
    page = template.replace(marker, new_cards, 1)

    known_options = set(
        match.group(1).strip().lower()
        for match in re.finditer(
            r'<option\s+value=["\']([^"\']+)["\']', page, flags=re.IGNORECASE
        )
    )
    categories = sorted(
        {
            str(post.get("category", "")).strip()
            for post in posts
            if str(post.get("category", "")).strip()
        },
        key=str.casefold,
    )
    extra_options = "".join(
        f'<option value="{_escape(category.lower())}">{_escape(category)}</option>'
        for category in categories
        if category.lower() not in known_options
    )
    if extra_options:
        page = re.sub(
            r'(id="blog-topic"[^>]*>)([\s\S]*?)(</select>)',
            lambda match: match.group(1) + match.group(2) + extra_options + match.group(3),
            page,
            count=1,
            flags=re.IGNORECASE,
        )
    return page.encode("utf-8")


def _render_editor(selected_id: str = "", message: str = "", error: str = "") -> str:
    posts = _load_posts()
    selected = next((post for post in posts if post.get("id") == selected_id), None)
    def value(key: str, default: str = "") -> str:
        return _escape(str(selected.get(key, default) if selected else default))

    categories = ["Hardware", "Software", "Design", "Website", "Team News"]
    current_category = str(selected.get("category", "")) if selected else ""
    if current_category and current_category not in categories:
        categories.append(current_category)
    category_options = "".join(
        f'<option value="{_escape(item)}" {"selected" if item == current_category else ""}>{_escape(item)}</option>'
        for item in categories
    )
    media_rows = ""
    if selected:
        for media in selected.get("media", []):
            if isinstance(media, dict) and str(media.get("url", "")).startswith("/"):
                media_rows += f'<label><input type="checkbox" name="remove_media" value="{_escape(media["url"])}"> Remove {_escape(str(media.get("name", "media")))}</label>'
    existing_link = (selected.get("links", []) or [{}])[0] if selected else {}
    search_topics = sorted(
        {str(post.get("category", "")).strip() for post in posts if str(post.get("category", "")).strip()},
        key=str.casefold,
    )
    search_topic_options = "".join(
        f'<option value="{_escape(topic)}">{_escape(topic)}</option>' for topic in search_topics
    )
    rows = "".join(
        f'<div class="editor-post" data-search="{_escape(" ".join(str(post.get(field, "")) for field in ("title", "excerpt", "body")))}"'
        f' data-topic="{_escape(str(post.get("category", "")))}" data-date="{_escape(str(post.get("date", "")))}">'
        f'<span><strong>{_escape(str(post.get("title", "Untitled")))}</strong> · {_escape(str(post.get("date", "")))}</span>'
        f'<span class="editor-post-actions"><a class="editor-button" href="/blog/edit?edit={_escape(str(post.get("id", "")))}">Edit</a>'
        f'<form action="/delete-post" method="post" onsubmit="return confirm(\'Delete this post?\')">'
        f'<input type="hidden" name="id" value="{_escape(str(post.get("id", "")))}"><button type="submit">Delete</button></form></span></div>'
        for post in posts
    ) or '<p>No published posts yet.</p>'
    notice = f'<p class="editor-notice" role="alert">{_escape(error)}</p>' if error else (
        f'<p class="editor-notice" role="status">{_escape(message)}</p>' if message else ""
    )
    content = f"""{notice}
      <section class="editor-panel" aria-label="Post form">
      <h2>{'Edit post' if selected else 'Publish a post'}</h2>
      <form class="editor-form" action="/publish" method="post" enctype="multipart/form-data">
        <input type="hidden" name="id" value="{value('id')}">
        <label>Title<input name="title" maxlength="120" required value="{value('title')}"></label>
        <div class="editor-grid">
          <label>Topic<select name="category" required>{category_options}</select></label>
          <label>Date<input name="date" type="date" required value="{value('date', date.today().isoformat())}"></label>
          <label>Card color<select name="theme"><option value="card-sand" {'selected' if value('theme') != 'card-teal' else ''}>Sand</option><option value="card-teal" {'selected' if value('theme') == 'card-teal' else ''}>Teal</option></select></label>
        </div>
        <label>Summary<textarea name="excerpt" maxlength="1200" rows="3" required>{value('excerpt')}</textarea></label>
        <label>Full post<textarea name="body" maxlength="12000" rows="8">{value('body')}</textarea></label>
        <div class="editor-grid">
          <label>Related link label (optional)<input name="link_label" maxlength="120" value="{_escape(str(existing_link.get('label', '')))}"></label>
          <label>Related HTTPS link (optional)<input name="link_url" type="url" value="{_escape(str(existing_link.get('url', '')))}"></label>
        </div>
        {'<div class="editor-media"><p>Attached media:</p>' + media_rows + '</div>' if media_rows else ''}
        <label>Add photos or videos<input name="media" type="file" accept="image/jpeg,image/png,image/gif,image/webp,video/mp4,video/webm,video/quicktime" multiple></label>
        <p>Images and MP4/WebM/MOV videos; up to 100 MB total per upload.</p>
        <div class="editor-actions"><button type="submit">{'Save changes' if selected else 'Publish post'}</button>{'<a class="editor-button" href="/blog/edit">Cancel editing</a>' if selected else ''}</div>
      </form>
      </section>
      <section class="editor-panel editor-post-list" aria-label="Published posts">
        <h2>Published posts</h2>
        <form class="editor-filters" id="editor-filters" role="search" aria-label="Search and filter published posts">
          <label for="editor-search">Search posts
            <input id="editor-search" type="search" placeholder="Search title or content" autocomplete="off">
          </label>
          <label for="editor-topic">Topic
            <select id="editor-topic"><option value="all">All topics</option>{search_topic_options}</select>
          </label>
          <label for="editor-date-mode">Date
            <select id="editor-date-mode"><option value="all">Any date</option><option value="day">Specific day</option><option value="range">Date range</option></select>
          </label>
          <div class="editor-date-fields" id="editor-day-fields" hidden>
            <label for="editor-day">Day<input id="editor-day" type="date" disabled></label>
          </div>
          <div class="editor-date-fields" id="editor-range-fields" hidden>
            <label for="editor-from">From<input id="editor-from" type="date" disabled></label>
            <label for="editor-to">To<input id="editor-to" type="date" disabled></label>
          </div>
          <div class="editor-filter-actions">
            <p id="editor-results" role="status" aria-live="polite"></p>
            <button type="reset">Clear filters</button>
          </div>
        </form>
        <p id="editor-empty" role="status" hidden>No posts match these filters.</p>
        <div id="editor-posts">{rows}</div>
        <p><a class="editor-button" href="https://www.surfbots.org/blog">View public blog</a></p>
      </section>"""
    return EDITOR_TEMPLATE.read_text(encoding="utf-8").replace("<!-- EDITOR_CONTENT -->", content, 1)


def _render_outreach_form(kind: str, values: dict[str, list[str]] | None = None,
                          error: str = "", success: bool = False) -> str:
    config = FORMS[kind]
    values = values or {}
    if success:
        content = '<div class="outreach-form-card"><h2>Thank you!</h2><p>Your response has been sent to the SURF Robotics team.</p><a class="btn btn-primary" href="/outreach">Back to outreach</a></div>'
    else:
        fields = []
        for question in config["questions"]:
            name = question["name"]
            label = _escape(question["label"])
            required = " <span aria-label=\"required\">*</span>" if question["required"] else ""
            selected = values.get(name, [])
            if question["type"] in {"checkbox", "radio"}:
                choices = "".join(
                    f'<label><input type="{question["type"]}" name="{name}" value="{_escape(option)}" {"checked" if option in selected else ""}> {_escape(option)}</label>'
                    for option in question["options"]
                )
                other = ""
                if "Other" in question["options"]:
                    other = f'<label for="{name}-other">If other, please specify<input id="{name}-other" name="{name}_other" maxlength="200" value="{_escape(values.get(name + "_other", [""])[0])}"></label>'
                fields.append(f'<fieldset class="outreach-field"><legend>{label}{required}</legend><div class="outreach-choices">{choices}</div>{other}</fieldset>')
            elif question["type"] == "textarea":
                fields.append(f'<div class="outreach-field"><label for="{name}">{label}{required}</label><textarea id="{name}" name="{name}" maxlength="4000" rows="5" {"required" if question["required"] else ""}>{_escape(selected[0] if selected else "")}</textarea></div>')
            else:
                fields.append(f'<div class="outreach-field"><label for="{name}">{label}{required}</label><input id="{name}" name="{name}" type="{question["type"]}" maxlength="200" value="{_escape(selected[0] if selected else "")}" {"required" if question["required"] else ""}></div>')
        note = ""
        if "note" in config:
            note = f'<p class="outreach-note">{_escape(config["note"])} <a href="/outreach/join">Team Application</a></p>'
        alert = f'<p class="outreach-status" role="alert">{_escape(error)}</p>' if error else ""
        content = f'''{alert}<form class="outreach-form-card" action="/submit-outreach" method="post">
          <input type="hidden" name="kind" value="{kind}">
          <input type="text" name="website" autocomplete="off" tabindex="-1" aria-hidden="true" style="position:absolute;left:-10000px" value="">
          <p>Fields marked * are required.</p>
          {"".join(fields)}
          {note}
          <button type="submit">Send response</button>
          <p class="outreach-note">{_escape(RESPONSE_NOTE)}</p>
        </form>'''
    return (OUTREACH_FORM_TEMPLATE.read_text(encoding="utf-8")
            .replace("<!-- PAGE_TITLE -->", _escape(config["title"]))
            .replace("<!-- PAGE_SUBTITLE -->", _escape(config["subtitle"]))
            .replace("<!-- FORM_CONTENT -->", content))


def _load_outreach_responses() -> list[dict]:
    with DATA_LOCK:
        if not OUTREACH_RESPONSES_FILE.exists():
            return []
        data = json.loads(OUTREACH_RESPONSES_FILE.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("outreach_responses.json must contain a list")
        return data


def _save_outreach_response(response: dict) -> None:
    with DATA_LOCK:
        OUTREACH_RESPONSES_FILE.parent.mkdir(parents=True, exist_ok=True)
        responses = _load_outreach_responses()
        responses.insert(0, response)
        temporary = OUTREACH_RESPONSES_FILE.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(responses, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, OUTREACH_RESPONSES_FILE)


def _delete_outreach_response(response_id: str) -> bool:
    with DATA_LOCK:
        responses = _load_outreach_responses()
        remaining = [response for response in responses if response.get("id") != response_id]
        if not response_id or len(remaining) == len(responses):
            return False
        temporary = OUTREACH_RESPONSES_FILE.with_suffix(".json.tmp")
        temporary.write_text(json.dumps(remaining, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, OUTREACH_RESPONSES_FILE)
        return True


def _validate_outreach_response(kind: str, values: dict[str, list[str]]) -> dict:
    config = FORMS[kind]
    answers = {}
    for question in config["questions"]:
        name = question["name"]
        selected = [value.strip() for value in values.get(name, []) if value.strip()]
        if question["type"] in {"checkbox", "radio"}:
            if any(value not in question["options"] for value in selected):
                raise ValueError(f"Choose a valid answer for {question['label']}")
            if question["type"] == "radio" and len(selected) > 1:
                raise ValueError(f"Choose one answer for {question['label']}")
            if "Other" in selected:
                other = values.get(name + "_other", [""])[0].strip()
                if not other or len(other) > 200:
                    raise ValueError(f"Please specify your other answer for {question['label']}")
                selected = [other if value == "Other" else value for value in selected]
            answer = selected if question["type"] == "checkbox" else (selected[0] if selected else "")
        else:
            answer = selected[0] if selected else ""
            limit = 4000 if question["type"] == "textarea" else 200
            if len(answer) > limit:
                raise ValueError(f"Your answer to {question['label']} is too long.")
            if question["type"] == "email" and answer and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", answer):
                raise ValueError("Enter a valid email address.")
        if question["required"] and not answer:
            raise ValueError(f"Please answer {question['label']}")
        answers[name] = answer
    return answers


def _render_outreach_responses(selected_kind: str = "all", deleted: bool = False) -> str:
    tabs = '<a href="/outreach-responses" class="' + ('active' if selected_kind == 'all' else '') + '">All</a>'
    for kind, config in FORMS.items():
        tabs += f'<a href="/outreach-responses?form={kind}" class="{"active" if selected_kind == kind else ""}">{_escape(config["title"])}</a>'
    responses = _load_outreach_responses()
    cards = []
    for response in responses:
        kind = response.get("kind", "")
        if kind not in FORMS or (selected_kind != "all" and selected_kind != kind):
            continue
        answers = response.get("answers", {})
        fields = "".join(
            f'<dt>{_escape(question["label"])}</dt><dd>{_escape(", ".join(answers.get(question["name"], [])) if isinstance(answers.get(question["name"]), list) else str(answers.get(question["name"], "")))}</dd>'
            for question in FORMS[kind]["questions"]
        )
        delete_form = (
            '<form action="/delete-outreach-response" method="post" '
            'onsubmit="return confirm(\'Delete this response permanently?\')">'
            f'<input type="hidden" name="id" value="{_escape(str(response.get("id", "")))}">'
            f'<input type="hidden" name="form" value="{_escape(selected_kind)}">'
            '<button type="submit" class="response-delete">Delete response</button></form>'
        )
        display_time = _escape(str(response.get("submitted_at", "")).replace("T", " ", 1))
        cards.append(f'<article class="response-card"><h2>{_escape(FORMS[kind]["title"])}</h2><time>{display_time}</time><dl>{fields}</dl>{delete_form}</article>')
    content = f'<div class="responses-head"><p class="section-eyebrow">Members only</p><a class="responses-back" href="/team">Back to members</a></div><nav class="responses-tabs" aria-label="Response types">{tabs}</nav><p>{len(cards)} {"response" if len(cards) == 1 else "responses"}</p>'
    if deleted:
        content += '<p class="responses-notice" role="status">Response deleted.</p>'
    content += "".join(cards) if cards else '<p class="responses-empty">No responses here yet.</p>'
    return OUTREACH_RESPONSES_TEMPLATE.read_text(encoding="utf-8").replace("<!-- RESPONSES_CONTENT -->", content, 1)


def _valid_session(request_handler: BaseHTTPRequestHandler) -> bool:
    cookie_header = request_handler.headers.get("Cookie", "")
    cookies = http.cookies.SimpleCookie()
    try:
        cookies.load(cookie_header)
    except http.cookies.CookieError:
        return False
    morsel = cookies.get(SESSION_COOKIE)
    if not morsel:
        return False
    try:
        encoded, signature = morsel.value.split(".", 1)
        expected = hmac.new(SESSION_SECRET, encoded.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected):
            return False
        padded = encoded + "=" * (-len(encoded) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        return (
            payload.get("email_hash") in ALLOWED_EMAIL_HASHES
            and int(payload.get("expires", 0)) > int(time.time())
        )
    except (ValueError, TypeError, json.JSONDecodeError, UnicodeError):
        return False


def _make_session(email_hash: str) -> str:
    payload = json.dumps(
        {"email_hash": email_hash, "expires": int(time.time()) + SESSION_SECONDS},
        separators=(",", ":"),
    ).encode("utf-8")
    encoded = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
    signature = hmac.new(SESSION_SECRET, encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{encoded}.{signature}"


def _navigation_comment_start(source: str, start: int) -> int:
    label = source.find("NAVIGATION", start)
    if label < 0:
        return -1
    return source.rfind("<!--", start, label + len("NAVIGATION"))


class SurfHandler(BaseHTTPRequestHandler):
    server_version = "SurfLocal/1.0"

    def log_message(self, format_string: str, *args: object) -> None:
        # Keep local logs useful without ever logging submitted passwords.
        super().log_message(format_string, *args)

    def _send_bytes(
        self,
        body: bytes,
        content_type: str,
        status: int = 200,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "same-origin")
        if extra_headers:
            for name, value in extra_headers.items():
                self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, page: str, status: int = 200) -> None:
        self._send_bytes(page.encode("utf-8"), "text/html; charset=utf-8", status)

    def _redirect(self, location: str, cookie: str | None = None) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def _read_form(self) -> dict[str, str]:
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("The form data was invalid.") from None
        if size < 0 or size > MAX_FORM_BYTES:
            raise ValueError("The form is too large.")
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/x-www-form-urlencoded":
            raise ValueError("Submit the form using the page controls.")
        raw = self.rfile.read(size).decode("utf-8", errors="replace")
        parsed = parse_qs(raw, keep_blank_values=True, max_num_fields=30)
        return {name: values[0] for name, values in parsed.items() if values}

    def _read_outreach_form(self) -> dict[str, list[str]]:
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("The form data was invalid.") from None
        if size < 0 or size > MAX_OUTREACH_FORM_BYTES:
            raise ValueError("The form is too large.")
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/x-www-form-urlencoded":
            raise ValueError("Submit the form using the page controls.")
        raw = self.rfile.read(size).decode("utf-8", errors="replace")
        return parse_qs(raw, keep_blank_values=True, max_num_fields=60)

    def _read_publish_form(self) -> tuple[dict[str, str], list[dict[str, object]]]:
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise ValueError("The form data was invalid.") from None
        if size < 0 or size > MAX_UPLOAD_BYTES + MAX_FORM_BYTES:
            raise ValueError("The upload is too large.")
        content_type = self.headers.get("Content-Type", "")
        if not content_type.lower().startswith("multipart/form-data"):
            raise ValueError("Submit the form using the page controls.")
        match = re.search(r"boundary=(?:\"([^\"]+)\"|([^;]+))", content_type, re.I)
        if not match:
            raise ValueError("The upload form boundary was missing.")
        boundary = (match.group(1) or match.group(2)).encode("utf-8")
        raw = self.rfile.read(size)
        delimiter = b"--" + boundary
        fields: dict[str, str] = {}
        uploads: list[dict[str, object]] = []
        for part in raw.split(delimiter)[1:]:
            if part.startswith(b"--"):
                break
            if part.startswith(b"\r\n"):
                part = part[2:]
            if b"\r\n\r\n" not in part:
                continue
            header_bytes, value = part.split(b"\r\n\r\n", 1)
            if value.endswith(b"\r\n"):
                value = value[:-2]
            headers = header_bytes.decode("utf-8", "replace")
            disposition = re.search(r'Content-Disposition:\s*[^\r\n]*name="([^"]+)"(?:;\s*filename="([^"]*)")?', headers, re.I)
            if not disposition:
                continue
            name, filename = disposition.group(1), disposition.group(2)
            if filename is None:
                decoded = value.decode("utf-8", "replace")
                fields[name] = fields[name] + "," + decoded if name == "remove_media" and name in fields else decoded
                continue
            type_match = re.search(r"Content-Type:\s*([^\r\n]+)", headers, re.I)
            media_type = (type_match.group(1).strip().lower() if type_match else "")
            if not filename or not value:
                continue
            if media_type not in ALLOWED_UPLOAD_TYPES:
                raise ValueError(f"Unsupported media type for {filename}.")
            uploads.append({"name": Path(filename).name, "type": media_type, "data": value})
        if sum(len(item["data"]) for item in uploads) > MAX_UPLOAD_BYTES:
            raise ValueError("Photos and videos must total 100 MB or less.")
        return fields, uploads

    def _login_page(self, failed: bool = False) -> str:
        source = MEMBERS_LOGIN_TEMPLATE.read_text(encoding="utf-8")
        error = '<p class="member-login-error" role="alert">Email or password was incorrect. Please try again.</p>' if failed else ""
        return source.replace("<!-- LOGIN_ERROR -->", error, 1)

    def _members_page(self) -> str:
        if not _valid_session(self):
            return self._login_page()
        source = TEAM_PAGE.read_text(encoding="utf-8")

        # Remove the client-side gate before returning authenticated content.
        overlay_start = source.find('<div id="password-overlay">')
        nav_start = _navigation_comment_start(source, overlay_start)
        if overlay_start >= 0 and nav_start > overlay_start:
            source = source[:overlay_start] + source[nav_start:]
        source = source.replace('<body class="page-inner login-locked">', '<body class="page-inner">', 1)

        script_start = source.find("       PASSWORD PROTECTION")
        if script_start >= 0:
            comment_start = source.rfind("<!--", 0, script_start)
            script_end = source.find("</body>", script_start)
            if comment_start >= 0 and script_end > script_start:
                source = source[:comment_start] + source[script_end:]

        return source

    def _serve_static(self, request_path: str) -> None:
        parts = [part for part in request_path.split("/") if part]
        if parts and parts[0] == "uploads" and (len(parts) != 2 or not re.fullmatch(r"[a-f0-9]{32}\.(?:jpg|png|gif|webp|mp4|webm|mov)", parts[-1])):
            self.send_error(404)
            return
        if parts and (parts[0].lower() == "__pycache__" or parts[-1].lower() in {"blog-editor.html", "blog-legacy-archive.txt", "members-login.html", "outreach-form.html", "outreach-responses.html"} or parts[-1].lower().endswith((".py", ".json", ".tmp", ".bat", ".md"))):
            self.send_error(404)
            return
        if any(part in {".", ".."} or part.startswith(".") for part in parts):
            self.send_error(404)
            return

        candidate = SITE_DIR.joinpath(*parts) if parts else SITE_DIR / "index.html"
        try:
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(SITE_DIR.resolve(strict=True))
        except (OSError, ValueError):
            if candidate.suffix:
                self.send_error(404)
                return
            candidate = candidate.with_suffix(".html")
            try:
                resolved = candidate.resolve(strict=True)
                resolved.relative_to(SITE_DIR.resolve(strict=True))
            except (OSError, ValueError):
                self.send_error(404)
                return

        if not resolved.is_file():
            self.send_error(404)
            return
        content_type, _ = mimetypes.guess_type(str(resolved))
        if resolved.suffix.lower() in {".html", ".htm"}:
            content_type = "text/html; charset=utf-8"
        self._send_bytes(resolved.read_bytes(), content_type or "application/octet-stream")

    def do_GET(self) -> None:
        path = unquote(urlsplit(self.path).path)
        if "\\" in path:
            self.send_error(404)
            return
        path = "/" + "/".join(part for part in path.split("/") if part)
        route = path.rstrip("/").lower() or "/"

        editor_host = self.headers.get("Host", "").split(":", 1)[0].lower() == "team.surfbots.org"
        if route in {"/team", "/team.html", "/members", "/members.html"}:
            if _valid_session(self):
                self._send_html(self._members_page())
            else:
                query = parse_qs(urlsplit(self.path).query)
                self._send_html(self._login_page(failed="login" in query and "failed" in query["login"]))
            return

        if route in {f"/outreach/{kind}" for kind in FORMS}:
            query = parse_qs(urlsplit(self.path).query)
            self._send_html(_render_outreach_form(route.rsplit("/", 1)[-1], success=query.get("sent") == ["1"]))
            return

        if route in {"/outreach-responses", "/outreach-responses.html"}:
            if not _valid_session(self):
                self._redirect("/team")
                return
            selected_kind = parse_qs(urlsplit(self.path).query).get("form", ["all"])[0]
            if selected_kind not in FORMS:
                selected_kind = "all"
            try:
                self._send_html(_render_outreach_responses(selected_kind, deleted=parse_qs(urlsplit(self.path).query).get("deleted") == ["1"]))
            except (OSError, ValueError, json.JSONDecodeError) as error:
                self._send_html(f"<h1>Could not load responses</h1><p>{_escape(str(error))}</p>", 500)
            return

        if route in {"/blog/edit", "/blog/edit.html"} or (editor_host and route in {"/blog", "/blog.html"}):
            if not _valid_session(self):
                self._redirect("/team")
                return
            query = parse_qs(urlsplit(self.path).query)
            try:
                self._send_html(_render_editor(
                    selected_id=query.get("edit", [""])[0],
                    message={"published": "Post published.", "updated": "Post updated.", "deleted": "Post deleted."}.get(query.get("status", [""])[0], ""),
                ))
            except (OSError, ValueError, json.JSONDecodeError) as error:
                self._send_html(f"<h1>Could not load editor</h1><p>{_escape(str(error))}</p>", 500)
            return

        if route in {"/blog", "/blog.html"}:
            try:
                self._send_bytes(_render_blog(), "text/html; charset=utf-8")
            except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as error:
                self._send_html(f"<h1>Could not load the blog</h1><p>{_escape(str(error))}</p>", 500)
            return

        self._serve_static(path)

    def do_POST(self) -> None:
        route = unquote(urlsplit(self.path).path).rstrip("/").lower()
        if route == "/logout":
            cookie = f"{SESSION_COOKIE}=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax"
            self._redirect("/team", cookie)
            return

        if route == "/submit-outreach":
            origin = self.headers.get("Origin", "")
            if origin and urlsplit(origin).netloc.lower() != self.headers.get("Host", "").lower():
                self.send_error(403, "Invalid request origin")
                return
            try:
                values = self._read_outreach_form()
            except ValueError as error:
                self.send_error(400, str(error))
                return
            kind = values.get("kind", [""])[0]
            if kind not in FORMS:
                self.send_error(400, "Unknown outreach form")
                return
            if values.get("website", [""])[0].strip():
                self._redirect(f"/outreach/{kind}?sent=1")
                return
            try:
                answers = _validate_outreach_response(kind, values)
                _save_outreach_response({
                    "id": uuid.uuid4().hex,
                    "kind": kind,
                    "submitted_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "answers": answers,
                })
            except ValueError as error:
                self._send_html(_render_outreach_form(kind, values=values, error=str(error)), 400)
                return
            except (OSError, json.JSONDecodeError):
                self._send_html(_render_outreach_form(kind, values=values, error="Could not save your response. Please try again later."), 500)
                return
            self._redirect(f"/outreach/{kind}?sent=1")
            return

        if route in {"/publish", "/delete-post", "/delete-outreach-response"} and not _valid_session(self):
            self._redirect("/team")
            return
        if route in {"/publish", "/delete-post", "/delete-outreach-response"}:
            origin = self.headers.get("Origin", "")
            if origin and urlsplit(origin).netloc.lower() != self.headers.get("Host", "").lower():
                self.send_error(403, "Invalid request origin")
                return

        try:
            if route == "/publish":
                form, uploads = self._read_publish_form()
            else:
                form = self._read_form()
                uploads = []
        except (ValueError, UnicodeError) as error:
            if route == "/publish":
                self._send_html(_render_editor(error=str(error)), 400)
            else:
                self.send_error(400, str(error))
            return

        if route == "/login":
            email = form.get("email", "").strip().lower()
            password = form.get("password", "")
            email_hash = hashlib.sha256(email.encode("utf-8")).hexdigest()
            password_hash = hashlib.sha256(password.encode("utf-8")).hexdigest()
            allowed_email = email_hash in ALLOWED_EMAIL_HASHES
            expected_password_hash = PASSWORD_HASH_BY_EMAIL.get(email_hash, PASSWORD_HASH)
            valid_password = hmac.compare_digest(password_hash, expected_password_hash)
            if allowed_email and valid_password:
                cookie = (
                    f"{SESSION_COOKIE}={_make_session(email_hash)}; Path=/; "
                    f"Max-Age={SESSION_SECONDS}; HttpOnly; SameSite=Lax"
                )
                self._redirect("/team", cookie)
            else:
                self._send_html(self._login_page(failed=True), 401)
            return

        if route == "/delete-post":
            post_id = form.get("id", "")
            with DATA_LOCK:
                posts = _load_posts()
                remaining = [post for post in posts if post.get("id") != post_id]
                if not post_id or len(remaining) == len(posts):
                    self.send_error(404, "Post not found")
                    return
                _save_posts(remaining)
            self._redirect("/blog/edit?status=deleted")
            return

        if route == "/delete-outreach-response":
            try:
                deleted = _delete_outreach_response(form.get("id", ""))
            except (OSError, ValueError, json.JSONDecodeError):
                self.send_error(500, "Could not delete response")
                return
            if not deleted:
                self.send_error(404, "Response not found")
                return
            selected_kind = form.get("form", "all")
            destination = "/outreach-responses?deleted=1"
            if selected_kind in FORMS:
                destination += f"&form={selected_kind}"
            self._redirect(destination)
            return

        if route == "/publish":
            post_id = form.get("id", "").strip()
            title = form.get("title", "").strip()
            category = form.get("category", "").strip()
            excerpt = form.get("excerpt", "").strip()
            body = form.get("body", "").replace("\r\n", "\n").replace("\r", "\n").strip()
            link_label = form.get("link_label", "").strip()
            link_url = form.get("link_url", "").strip()
            theme = form.get("theme", "card-sand")
            raw_date = form.get("date", "").strip() or date.today().isoformat()
            if not title or not category or not excerpt:
                self._send_html(
                    _render_editor(selected_id=post_id, error="Add a title, topic, and summary before publishing."), 400
                )
                return
            if len(title) > 120 or len(category) > 40 or len(excerpt) > 1200 or len(body) > 12000:
                self._send_html(
                    _render_editor(selected_id=post_id, error="One or more fields are longer than the allowed limit."),
                    400,
                )
                return
            if len(link_label) > 120 or len(link_url) > 2000 or (link_url and not link_url.startswith("https://")):
                self._send_html(_render_editor(selected_id=post_id, error="Use an HTTPS link and a label under 120 characters."), 400)
                return
            try:
                parsed_date = date.fromisoformat(raw_date).isoformat()
            except ValueError:
                self._send_html(_render_editor(selected_id=post_id, error="Choose a valid post date."), 400)
                return
            if theme not in {"card-sand", "card-teal"}:
                theme = "card-sand"

            media = []
            new_post = {
                "id": post_id or uuid.uuid4().hex,
                "title": title,
                "category": category,
                "theme": theme,
                "date": parsed_date,
                "excerpt": excerpt,
                "body": body,
                "media": media,
                "links": [{"label": link_label or link_url, "url": link_url}] if link_url else [],
            }
            try:
                with DATA_LOCK:
                    posts = _load_posts()
                    existing = next((post for post in posts if post.get("id") == post_id), None) if post_id else None
                    if post_id and existing is None:
                        self.send_error(404, "Post not found")
                        return
                    if existing:
                        removed = set(form.get("remove_media", "").split(","))
                        new_post["media"] = [item for item in existing.get("media", []) if item.get("url") not in removed]
                    if uploads:
                        UPLOAD_DIR.mkdir(exist_ok=True)
                    for upload in uploads:
                        suffix = ALLOWED_UPLOAD_TYPES[str(upload["type"])]
                        stored_name = f"{uuid.uuid4().hex}{suffix}"
                        (UPLOAD_DIR / stored_name).write_bytes(upload["data"])
                        new_post["media"].append({"name": str(upload["name"]), "type": str(upload["type"]), "url": f"/uploads/{stored_name}"})
                    if existing:
                        posts[posts.index(existing)] = new_post
                    else:
                        posts.insert(0, new_post)
                    _save_posts(posts)
            except (OSError, ValueError, json.JSONDecodeError) as error:
                self._send_html(
                    _render_editor(selected_id=post_id, error=f"The post could not be saved: {error}"), 500
                )
                return
            self._redirect("/blog/edit?status=" + ("updated" if post_id else "published"))
            return

        self.send_error(404)


def main() -> None:
    if not (SITE_DIR / "index.html").is_file():
        raise SystemExit("The imported site files are missing from the testing folder.")
    if not BLOG_TEMPLATE.is_file():
        raise SystemExit("blog.html is missing from the testing folder.")
    if not EDITOR_TEMPLATE.is_file():
        raise SystemExit("blog-editor.html is missing from the testing folder.")
    if not OUTREACH_FORM_TEMPLATE.is_file() or not OUTREACH_RESPONSES_TEMPLATE.is_file():
        raise SystemExit("The outreach page templates are missing from the testing folder.")
    if not TEAM_PAGE.is_file():
        raise SystemExit("team.html is missing from the imported site files.")
    if not MEMBERS_LOGIN_TEMPLATE.is_file():
        raise SystemExit("members-login.html is missing from the testing folder.")

    server = ThreadingHTTPServer((HOST, PORT), SurfHandler)
    print(f"Surf Robotics local site: http://{HOST}:{PORT}")
    print("Press Ctrl+C to stop the server.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping local site.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
