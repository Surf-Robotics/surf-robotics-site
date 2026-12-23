"""Editable website copy and page sections, without editing executable templates."""
from collections import Counter
from hashlib import sha256
from html import escape, unescape
from html.parser import HTMLParser
import json
import re
from urllib.parse import parse_qsl, urlsplit

from bs4 import BeautifulSoup
from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, session
from jinja2 import BaseLoader
from markupsafe import Markup

from . import activity, auth, store
from .db import get_db

bp = Blueprint('page_editor', __name__)

# The existing structured editors remain the source of truth for their data.
# These entries expose the remaining template copy and sections on each page.
PAGES = {
    'home': ('Home', '/', ('index.html', 'season-highlights.html', 'event-time.html'), '/home/edit'),
    'about': ('About Us', '/about', ('about.html',), '/about/edit'),
    'season': ('Season', '/season', ('season.html',), '/season/edit'),
    'robot': ('Robot', '/robot', ('robot.html',), '/robot/edit'),
    'blog': ('Blog', '/blog', ('blog.html',), '/blog/edit'),
    'outreach': ('Outreach', '/outreach', ('outreach.html',), '/pages/outreach/edit'),
    'live-media': ('Live & Media', '/live-media', ('live-media.html', 'reminders.html', 'event-time.html', 'gallery.html'), '/site-editor/settings'),
    'sponsors': ('Sponsors', '/sponsors', ('sponsors.html',), None),
    'resources': ('FTC resources', '/resources', ('resources.html',), None),
    'team': ('Members Only', '/team', ('content-page.html', 'member-outreach-entry.html'), '/pages/team/edit'),
    'login': ('Members sign-in', '/team', ('members-login.html',), None),
    'ai': ('Surf AI', '/ai', ('AI.html',), '/pages/ai/edit'),
    'outreach-join': ('Team application', '/outreach/join', ('outreach-form.html',), '/site-editor/forms'),
    'outreach-address': ('Address request', '/outreach/request-address', ('outreach-form.html',), '/site-editor/forms'),
    'outreach-contact': ('Contact form', '/outreach/reach-out', ('outreach-form.html',), '/site-editor/forms'),
    'viewer': ('Livestream sign-in', '/live-media/register', ('viewer-registration.html',), None),
    'downloads': ('Surf Chat downloads', '/surf-chat', ('surf-chat-downloads.html',), None),
    'download-confirm': ('Surf Chat download confirmation', '/surf-chat/download/windows', ('surf-chat-confirm.html',), None),
    'workshop-signup': ('Workshop registration', '/workshops/register', ('workshop-signup.html',), '/team/outreach/workshops'),
    'workshop-password': ('Workshop password', '/workshops/password', ('workshop-password.html',), None),
    'workshop-check-email': ('Workshop email confirmation instructions', '/workshops/check-email', ('workshop-check-email.html',), None),
    'workshop-verify': ('Workshop email confirmation', '/workshops/verify/example', ('workshop-verify.html',), None),
    'workshop-complete': ('Workshop registration complete', '/workshops/complete', ('workshop-complete.html',), None),
    'workshop-account': ('Workshop family account', '/workshops/account', ('workshop-account.html',), None),
    'team-outreach': ('Team outreach menu', '/team/outreach', ('member-outreach.html',), '/team/outreach/workshops'),
    'team-todo': ('Team to-do list', '/team-todo', ('team-todo.html',), None),
    'materials': ('Materials', '/materials', ('materials.html',), None),
    'materials-request': ('Materials request', '/materials/request', ('materials-form.html',), None),
    'materials-edit': ('Edit a materials request', '/materials/edit', ('materials-form.html',), None),
    'outreach-responses': ('Outreach responses', '/outreach-responses', ('outreach-responses.html',), None),
    'whiteboard': ('Whiteboard', '/whiteboard', ('whiteboard.html',), None),
    'scouting': ('Outreach scouting', '/team/outreach/scouting', ('scouting-page.html', 'scouting-dashboard.html'), None),
    'workshop-management': ('Workshop management', '/team/outreach/workshops', ('workshop-management.html',), '/team/outreach/workshops'),
    'member-activity': ('Member activity', '/member-activity', ('member-activity.html',), None),
    'change-password': ('Change password', '/change-password', ('change-password.html',), None),
    'comment-delete': ('Blog comment confirmation', '/blog/comment/delete', ('blog-comment-delete.html',), None),
    'scouting-editor': ('Scouting form editor', '/scouting/groups/example/edit', ('scouting-editor.html',), '/team/outreach/scouting'),
    'scouting-results': ('Scouting results', '/scouting/groups/example', ('scouting-results.html', 'scouting-macros.html'), '/team/outreach/scouting'),
    'scouting-fill': ('Scouting form', '/scouting/fill', ('scouting-fill.html', 'scouting-macros.html'), '/team/outreach/scouting'),
    'error': ('Error pages', '/missing-page', ('error.html',), None),
}

MATERIALS_COPY = {
    'request_title': 'Materials request form', 'edit_title': 'Edit parts request',
    'request_intro': 'Use this form to request parts for the robot or team.', 'edit_intro': 'Update the request details.',
    'name': 'Name', 'email': 'Email', 'vendor': 'Vendor or store', 'link': 'Item link',
    'specifications': 'Specifications', 'quantity': 'Quantity', 'urgency': 'Urgency',
    'usage': 'What will you use this for?', 'comments': 'Comments', 'order_status': 'Order status',
    'choose_urgency': 'Choose urgency', 'success': 'Your parts request has been saved.',
    'submit': 'Submit request', 'save': 'Save changes', 'back_sheet': 'Back to spreadsheet', 'back_team': 'Back to members',
}
OUTREACH_COPY = {
    'required': 'Fields marked * are required.', 'other': 'If other, please specify',
    'application': 'Team Application', 'send': 'Send response', 'thanks': 'Thank you!',
    'sent': 'Your response has been sent to the SURF Robotics team.', 'back': 'Back to outreach',
}
HOME_COPY = {
    'current_season': 'Current Season', 'updates_title': 'From the team', 'view_posts': 'View all posts',
    'read_post': 'Read post', 'no_posts': 'No posts yet. Check back soon for team updates.',
}
SEASON_COPY = {
    'challenge': 'The Challenge', 'game': 'FTC Game', 'view_robots': 'View our robots',
    'design_history': 'How We Got Here', 'record_heading': 'Season Record', 'results_heading': 'Competition Results',
    'documentation': 'Documentation', 'team_update': 'Team update',
    'no_design': 'Design updates will be added soon.', 'no_results': 'Competition results will be posted here.',
    'result': 'Result', 'record': 'Record', 'awards': 'Awards',
}
BLOG_COPY = {
    'read_more': 'Read more', 'read_less': 'Read less', 'show_more': 'Show more', 'show_less': 'Show less',
    'no_comments': 'No comments yet.', 'name': 'Name (optional)', 'comment': 'Comment', 'submit': 'Submit',
}

TEMPLATES = {name for _, _, names, _ in PAGES.values() for name in names}
VOID = {'area', 'base', 'br', 'col', 'embed', 'hr', 'img', 'input', 'link', 'meta', 'param', 'source', 'track', 'wbr'}
TEXT_TAGS = {'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'p', 'span', 'strong', 'em', 'b', 'i', 'a', 'button',
             'label', 'legend', 'li', 'dt', 'dd', 'div', 'th', 'td', 'caption', 'blockquote',
             'figcaption', 'summary', 'small', 'option', 'time', 'title'}
SKIP_TAGS = {'script', 'style', 'textarea', 'pre', 'code', 'template'}
ATTRS = re.compile(r'''\b(href|src|poster|alt|placeholder|aria-label|title)\s*=\s*(["'])(.*?)\2''', re.I | re.S)
FIELDS = {}


def _offsets(source):
    result = [0]
    for match in re.finditer('\n', source):
        result.append(match.end())
    return result


class _TemplateFields(HTMLParser):
    """Find literal display copy in a template; leave dynamic data and scripts alone."""
    def __init__(self, name, source):
        super().__init__(convert_charrefs=True)
        self.name, self.source = name, source
        self.lines, self.stack, self.counts, self.paths = _offsets(source), [], Counter(), Counter()
        self.replacements, self.fields = [], []
        self.generated = [(match.start(), match.end()) for match in re.finditer(
            r'<!--\s*DYNAMIC_([A-Z0-9_]+)_START\s*-->[\s\S]*?<!--\s*DYNAMIC_\1_END\s*-->', source)]

    def position(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def generated_region(self):
        return any(start <= self.position() < end for start, end in self.generated)

    def field(self, kind, tag, raw, path):
        default = unescape(raw)
        identity = (path, kind, tag)
        self.counts[identity] += 1
        digest = sha256((self.name + '\0' + '\0'.join(identity) + '\0' + str(self.counts[identity])).encode()).hexdigest()[:20]
        key = self.name + ':' + digest
        self.fields.append({'key': key, 'kind': kind, 'tag': tag, 'default': default})
        return '{{ editable_value(' + json.dumps(key) + ',' + json.dumps(raw, ensure_ascii=True) + ') }}'

    def handle_starttag(self, tag, attrs):
        raw = self.get_starttag_text()
        values = dict(attrs)
        parent = self.stack[-1][1] if self.stack else ''
        identity = values.get('id') or ' '.join(sorted((values.get('class') or '').split())) or tag
        self.paths[(parent, tag, identity)] += 1
        path = parent + '/' + sha256((tag + '\0' + identity + '\0' + str(self.paths[(parent, tag, identity)])).encode()).hexdigest()[:12]
        if not self.generated_region() and not any(item[0] in SKIP_TAGS for item in self.stack) and tag not in SKIP_TAGS:
            for match in ATTRS.finditer(raw):
                attr, value = match.group(1).lower(), match.group(3)
                if (attr == 'href' and tag != 'a') or (attr in {'src', 'poster'} and tag not in {'img', 'video', 'source', 'iframe'}):
                    continue
                if tag == 'iframe' and attr == 'poster':
                    continue
                if attr == 'alt' and tag != 'img':
                    continue
                if attr == 'placeholder' and tag not in {'input', 'textarea'}:
                    continue
                if not value.strip() or any(token in value for token in ('{{', '{%', '{#')):
                    continue
                kind = 'link' if attr == 'href' else 'embed' if tag == 'iframe' and attr == 'src' else 'media' if attr in {'src', 'poster'} else 'text'
                replacement = self.field(kind, tag + ' ' + attr, value, path)
                start = self.position() + match.start(3)
                self.replacements.append((start, start + len(value), replacement))
        if tag not in VOID:
            self.stack.append((tag, path))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID and self.stack and self.stack[-1][0] == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break

    def handle_data(self, data):
        if self.generated_region() or not self.stack or self.stack[-1][0] not in TEXT_TAGS or any(tag in SKIP_TAGS for tag, _ in self.stack):
            return
        start = self.position()
        end = self.source.find('<', start)
        if end < 0:
            end = len(self.source)
        raw = self.source[start:end]
        if unescape(raw) != data:
            return
        tokens = re.compile(r'({{[\s\S]*?}}|{%[\s\S]*?%}|{#[\s\S]*?#})')
        for match in re.finditer(r'[^\0]+', tokens.sub(lambda found: '\0' * len(found.group()), raw)):
            part = raw[match.start():match.end()]
            if any(token in part for token in ('{{', '{%', '{#', '%}', '}}', '#}')):
                continue
            value = part.strip()
            if not value or not re.search(r'[A-Za-z\u4e00-\u9fff]', unescape(value)) or len(value) > 4000:
                continue
            leading = len(part) - len(part.lstrip())
            position = start + match.start() + leading
            self.replacements.append((position, position + len(value), self.field('text', self.stack[-1][0], value, self.stack[-1][1])))


def instrument(name, source):
    parser = _TemplateFields(name, source)
    parser.feed(source)
    for match in re.finditer(r'{%\s*block\s+title\s*%}([^<{]+?){%\s*endblock\s*%}', source):
        raw = match.group(1)
        value = raw.strip()
        if value and not any(token in value for token in ('{{', '{%', '{#')):
            start = match.start(1) + len(raw) - len(raw.lstrip())
            parser.replacements.append((start, start + len(value), parser.field('text', 'title', value, '/block-title')))
    FIELDS[name] = parser.fields
    for start, end, replacement in sorted(parser.replacements, reverse=True):
        source = source[:start] + replacement + source[end:]
    return source


class EditableLoader(BaseLoader):
    def __init__(self, wrapped):
        self.wrapped = wrapped

    def get_source(self, environment, template):
        source, filename, uptodate = self.wrapped.get_source(environment, template)
        return (instrument(template, source) if template in TEMPLATES else source), filename, uptodate

    def list_templates(self):
        return self.wrapped.list_templates()


def page_for_request():
    if g.get('page_editor_force'):
        return g.page_editor_force
    path = request.path.rstrip('/') or '/'
    endpoints = {'downloads.download': 'download-confirm', 'site.blog_posts_page': 'blog', 'scouting.edit_group': 'scouting-editor',
                 'scouting.group_results': 'scouting-results', 'scouting.fill': 'scouting-fill',
                 'scouting.submit': 'scouting-fill'}
    if request.endpoint in endpoints:
        return endpoints[request.endpoint]
    if request.endpoint == 'site.material_save':
        return 'materials-edit' if path == '/update-material' else 'materials-request'
    if request.endpoint == 'site.login':
        return 'login'
    if request.endpoint == 'site.submit_outreach':
        return {'join': 'outreach-join', 'reach-out': 'outreach-contact', 'request-address': 'outreach-address'}.get(request.form.get('kind'))
    aliases = {'/index.html': '/', '/about.html': '/about', '/season.html': '/season', '/robot.html': '/robot',
               '/blog.html': '/blog', '/outreach.html': '/outreach', '/members': '/team', '/members.html': '/team', '/team.html': '/team'}
    path = aliases.get(path, path)
    if path == '/team':
        return 'team' if g.get('user') else 'login'
    if path.startswith('/workshops/verify/'):
        return 'workshop-verify'
    for key, (_, url, _, _) in PAGES.items():
        if url == path:
            return key
    return None


def saved(page, draft=False):
    published = store.setting('page_editor:' + page, {})
    return store.setting('page_editor_draft:' + page, published) if draft else published


def editable_value(key, default):
    forced = g.get('page_editor_force')
    page = forced or page_for_request()
    if page:
        preview = bool(forced) or (request.args.get('page_preview') == '1' and bool(g.get('user')))
        cache = g.setdefault('page_editor_cache', {})
        if (page, preview) not in cache:
            cache[(page, preview)] = saved(page, preview).get('fields', {})
        value = cache[(page, preview)].get(key)
        if value is not None:
            return value
    return Markup(default)


def generated_value(key, default):
    value = editable_value('generated:' + key, escape(default))
    # A generated label is escaped by its caller, not by Jinja.
    return default if isinstance(value, Markup) else value


def init_app(app):
    app.jinja_loader = EditableLoader(app.jinja_loader)
    app.jinja_env.globals['editable_value'] = editable_value


def catalog(page):
    for name in PAGES[page][2]:
        if name not in FIELDS:
            current_app.jinja_loader.get_source(current_app.jinja_env, name)
    fields = [field for name in PAGES[page][2] for field in FIELDS.get(name, [])]
    manual, prefix = ({'home': (HOME_COPY, 'home:'), 'season': (SEASON_COPY, 'season:'), 'blog': (BLOG_COPY, 'blog:')}.get(page)
                      or ((MATERIALS_COPY, 'materials:') if page in {'materials-request', 'materials-edit'} else None)
                      or ((OUTREACH_COPY, 'outreach:') if page.startswith('outreach-') and page != 'outreach-responses' else ({}, '')))
    return fields + [{'key': 'generated:' + prefix + key, 'kind': 'text', 'tag': 'form', 'default': value}
                     for key, value in manual.items()]


class _Sections(HTMLParser):
    """Locate page sections and keep each one in its existing layout container."""
    def __init__(self, source):
        super().__init__(convert_charrefs=True)
        self.source, self.lines = source, _offsets(source)
        self.stack, self.sections, self.counts, self.paths = [], [], Counter(), Counter()
        self.main_end = None

    def position(self):
        line, column = self.getpos()
        return self.lines[line - 1] + column

    def handle_starttag(self, tag, attrs):
        marker = None
        values = dict(attrs)
        parent = self.stack[-1][2] if self.stack else ''
        identity = values.get('data-cms-section') or values.get('id') or ' '.join(sorted((values.get('class') or '').split())) or tag
        self.paths[(parent, tag, identity)] += 1
        path = ('root' if tag == 'main' else parent + '/' + sha256(
            (tag + '\0' + identity + '\0' + str(self.paths[(parent, tag, identity)])).encode()).hexdigest()[:12])
        in_main = any(item[0] == 'main' for item in self.stack)
        if tag == 'section' and in_main:
            self.counts[(parent, identity)] += 1
            key = 'b' + sha256((parent + '\0' + identity + '\0' + str(self.counts[(parent, identity)])).encode()).hexdigest()[:20]
            marker = {'key': key, 'group': parent, 'start': self.position(),
                      'open_end': self.position() + len(self.get_starttag_text())}
        if tag not in VOID:
            self.stack.append((tag, marker, path))

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID and self.stack and self.stack[-1][0] == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        if tag == 'main' and self.main_end is None:
            self.main_end = self.position()
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                marker = self.stack[index][1]
                if marker is not None:
                    close = self.source.find('>', self.position())
                    if close >= 0:
                        marker['end'] = close + 1
                        fragment = BeautifulSoup(self.source[marker['start']:marker['end']], 'html.parser')
                        heading = fragment.find(['h1', 'h2', 'h3', 'h4'])
                        marker['label'] = heading.get_text(' ', strip=True)[:160] if heading else 'Section ' + str(len(self.sections) + 1)
                        self.sections.append(marker)
                del self.stack[index:]
                break


def sections_from_html(html):
    parser = _Sections(html)
    parser.feed(html)
    parser.sections.sort(key=lambda item: item['start'])
    return parser


def custom_section(section):
    from .content import without_photo_links
    content = without_photo_links(section.get('body', ''))
    title = escape(section.get('title', ''))
    tone = ' section-sand' if section.get('tone') == 'sand' else ''
    media = section.get('media', {})
    asset = ''
    if media:
        url, mime, name = (escape(str(media.get(key, '')), quote=True) for key in ('url', 'type', 'name'))
        if mime.startswith('image/'):
            asset = f'<img class="cms-media" src="{url}" alt="{name}" loading="lazy">'
        elif mime.startswith('video/'):
            asset = f'<video class="cms-media" src="{url}" controls preload="metadata"></video>'
        else:
            asset = f'<a class="btn btn-primary" href="{url}">{name}</a>'
    return f'<section class="section{tone}"><div class="container"><h2 class="section-title-sm">{title}</h2><div class="cms-copy">{content}</div>{asset}</div></section>'


def apply_layout(html, page=None, preview=None):
    forced = page is not None
    page = page or page_for_request()
    if not page or (request.environ.get('page_editor.sample') and not forced):
        return html
    if preview is None:
        preview = request.args.get('page_preview') == '1' and bool(g.get('user'))
    data = saved(page, preview)
    order, hidden, removed, custom = data.get('order', []), set(data.get('hidden', [])), set(data.get('removed', [])), data.get('sections', {})
    if not order and not hidden and not removed and not custom:
        return html
    original = sections_from_html(html)
    if original.main_end is None:
        return html
    groups = {}
    for item in original.sections:
        groups.setdefault(item['group'], []).append(item)
    primary = 'root' if 'root' in groups else next(iter(groups), 'root')
    groups.setdefault(primary, [])
    # Apply inner areas first, then re-scan before moving their parent sections.
    # This avoids overlapping replacements when one section contains another.
    for group in sorted(groups, key=lambda value: value.count('/'), reverse=True):
        parsed = sections_from_html(html)
        items = [item for item in parsed.sections if item['group'] == group]
        replacements = []
        builtins = {item['key']: html[item['start']:item['end']] for item in items}
        blocks = dict(builtins)
        if group == primary:
            blocks.update({key: custom_section(value) for key, value in custom.items()})
        ordered = list(dict.fromkeys([key for key in order if key in blocks] + list(blocks)))
        visible = [blocks[key] for key in ordered if key not in hidden and key not in removed]
        # Keep hidden interactive widgets in the DOM so their scripts can initialize.
        visible.extend(re.sub(r'<section\b', '<section hidden data-page-hidden style="display:none !important"', builtins[key], count=1, flags=re.I)
                       for key in ordered if key in hidden and key not in removed and key in builtins)
        if not items:
            if group == primary and visible:
                replacements.append((parsed.main_end, parsed.main_end, ''.join(visible)))
        else:
            for index, item in enumerate(items):
                content = visible[index] if index < len(visible) else ''
                if index == len(items) - 1:
                    content += ''.join(visible[len(items):])
                replacements.append((item['start'], item['end'], content))
        for start, end, value in sorted(replacements, reverse=True):
            html = html[:start] + value + html[end:]
    return html


def sample_html(page):
    app = current_app._get_current_object()
    if page != 'login':
        session_values = dict(session)
        keys = ('user', 'workshop_user', 'admin', 'member_full_access', 'page_editor_force')
        previous = {key: (key in g, g.get(key)) for key in keys}
        try:
            with app.test_client() as client:
                with client.session_transaction() as state:
                    state.update(session_values)
                response = client.get(PAGES[page][1], query_string={'page_preview': '1'},
                                      environ_overrides={'page_editor.sample': True})
                if response.status_code == 200 and response.mimetype == 'text/html':
                    return response.get_data(as_text=True)
        finally:
            for key, (present, value) in previous.items():
                if present:
                    setattr(g, key, value)
                else:
                    g.pop(key, None)
    # These screens normally require an in-progress registration or sign-in.
    previous_force = g.get('page_editor_force')
    try:
        g.page_editor_force = page
        return render_template(PAGES[page][2][0], error='', invalid=True, values={}, identity=None,
                               mail_enabled=False, workshop_events=[], calendar_events=[], registrations=[],
                               team_account=False, surf_chat_desktop=False, surf_chat_native=False,
                               google_nonce='', event={'state': 'ended', 'name': '', 'day': '', 'date_label': ''},
                               group={'id': 'preview', 'title': 'Example scouting form', 'event_date': '',
                                      'revision': 1, 'questions': [], 'instructions': ''},
                               rows=[], metrics=[], question_types=[], submission='preview',
                               comment={'id': 'preview', 'display_name': 'Example', 'post_title': '', 'body': ''},
                               title='404' if page == 'error' else '', message='',
                               release={'key': 'windows', 'platform': 'Windows', 'requires': '', 'install': '', 'available': False})
    except Exception:
        current_app.logger.info('No section preview available for page %s', page)
        return ''
    finally:
        if previous_force is None:
            g.pop('page_editor_force', None)
        else:
            g.page_editor_force = previous_force


def sections_for_editor(page, data):
    builtins = sections_from_html(sample_html(page)).sections
    primary = 'root' if any(item['group'] == 'root' for item in builtins) else (builtins[0]['group'] if builtins else 'root')
    mapping = {item['key']: {'key': item['key'], 'label': item['label'], 'group': item['group'], 'builtin': True} for item in builtins}
    mapping.update({key: dict(value, key=key, group=primary, builtin=False) for key, value in data.get('sections', {}).items()})
    order = list(dict.fromkeys([key for key in data.get('order', []) if key in mapping] + list(mapping)))
    groups = {primary: []}
    for key in order:
        groups.setdefault(mapping[key]['group'], []).append(mapping[key])
    return list(groups.values())


def safe_field_value(field, value):
    value = value.strip()
    if len(value) > 4000:
        raise ValueError('Keep each page field under 4,000 characters.')
    if field['kind'] == 'embed':
        if not value:
            raise ValueError('Use a YouTube embed URL with a valid video ID.')
        parsed = urlsplit(value)
        options = parse_qsl(parsed.query, keep_blank_values=True)
        if (parsed.scheme != 'https' or parsed.netloc.lower() not in {'www.youtube.com', 'www.youtube-nocookie.com'}
                or not re.fullmatch(r'/embed/[A-Za-z0-9_-]{11}', parsed.path) or parsed.fragment
                or any(key not in {'start', 'end', 'playsinline', 'rel', 'controls'} or not re.fullmatch(r'\d{1,8}', option)
                       for key, option in options)):
            raise ValueError('Use a YouTube embed URL with a valid video ID.')
        return value
    if field['kind'] in ('link', 'media') and value:
        from .content import safe_url
        if value.startswith('#') and re.fullmatch(r'#[A-Za-z0-9_.:-]+', value):
            if field['kind'] != 'link':
                raise ValueError('Choose a media URL or a file from the media library.')
            return value
        value = safe_url(value)
        if field['kind'] == 'media' and value.startswith('mailto:'):
            raise ValueError('Choose a media URL or a file from the media library.')
        if value.startswith('/media/'):
            ident = value.removeprefix('/media/')
            if not re.fullmatch(r'[a-f0-9]{32}', ident) or not get_db().execute('SELECT 1 FROM assets WHERE id=?', (ident,)).fetchone():
                raise ValueError('The selected media no longer exists.')
    return value


@bp.route('/site-editor/pages/<page>', methods=['GET', 'POST'])
@auth.member_required
def edit(page):
    if page not in PAGES:
        abort(404)
    fields = catalog(page)
    if request.method == 'POST':
        from .content import clean_html
        values = {}
        for field in fields:
            raw = request.form.get('field__' + field['key'], field['default'])
            if raw.strip() != field['default'].strip():
                values[field['key']] = safe_field_value(field, raw)
        order = request.form.getlist('section_order')
        if len(order) > 120 or len(set(order)) != len(order) or any(not re.fullmatch(r'[bc][A-Za-z0-9_-]{1,80}', key) for key in order):
            raise ValueError('The section list is invalid or too long.')
        sections = {}
        for key in order:
            if not key.startswith('c'):
                continue
            title = request.form.get('section__' + key + '__title', '').strip()
            body = request.form.get('section__' + key + '__body', '')
            if len(title) > 200 or len(body) > 100000:
                raise ValueError('A section is too long.')
            item = {'title': title, 'body': clean_html(body),
                    'tone': 'sand' if request.form.get('section__' + key + '__tone') == 'sand' else 'default'}
            ident = request.form.get('section__' + key + '__asset', '')
            if ident:
                asset = get_db().execute('SELECT id,mime,name FROM assets WHERE id=?', (ident,)).fetchone()
                if not asset:
                    raise ValueError('The selected media no longer exists.')
                item['media'] = {'url': '/media/' + ident, 'type': asset['mime'], 'name': asset['name']}
            sections[key] = item
        hidden = [key for key in order if key.startswith('b') and
                  (key in request.form.getlist('hidden_section') or request.form.get('visibility__' + key) == 'hide')]
        removed = [key for key in order if key.startswith('b') and request.form.get('visibility__' + key) == 'remove']
        data = {'fields': values, 'order': order, 'hidden': hidden, 'removed': removed, 'sections': sections}
        draft = request.form.get('intent') == 'draft'
        store.set_setting(('page_editor_draft:' if draft else 'page_editor:') + page, data)
        if not draft:
            get_db().execute('DELETE FROM settings WHERE key=?', ('page_editor_draft:' + page,))
        private = page in {'team', 'team-outreach', 'team-todo', 'materials', 'materials-request', 'outreach-responses', 'whiteboard', 'scouting'}
        store.sync_assets('page-layout-draft' if draft else 'page-layout', page, data, not draft and not private)
        if not draft:
            store.sync_assets('page-layout-draft', page, {}, False)
        activity.record('page_draft_saved' if draft else 'page_published', PAGES[page][0])
        flash('Draft saved.' if draft else 'Page published.')
        return redirect('/site-editor/pages/' + page, code=303)
    data = saved(page, True)
    assets = [dict(row) for row in get_db().execute('SELECT id,name,mime FROM assets ORDER BY created_at DESC')]
    return render_template('page-editor.html', page_id=page, page=PAGES[page], fields=fields,
                           data=data, sections=sections_for_editor(page, data), assets=assets)


@bp.get('/site-editor/pages/<page>/preview')
@auth.member_required
def preview(page):
    if page not in PAGES:
        abort(404)
    html = sample_html(page)
    if not html:
        abort(404, 'This page cannot be previewed until its required data is available.')
    html = apply_layout(html, page=page, preview=True)
    notice = ('<div role="status" style="padding:12px;text-align:center;background:#fff1c8;color:#102e38;">'
              'Draft preview. Forms are disabled in this preview.</div>')
    html = re.sub(r'(<body\b[^>]*>)', lambda match: match.group(1) + notice, html, count=1, flags=re.I)
    return re.sub(r'</body\s*>', '<script>document.addEventListener("submit",function(e){e.preventDefault();},true);</script></body>', html, count=1, flags=re.I)
