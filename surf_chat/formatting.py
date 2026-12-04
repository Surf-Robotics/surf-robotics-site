"""Conservative storage format for rich chat messages and attachment previews."""
import re
from html.parser import HTMLParser

import bleach
from bleach.css_sanitizer import CSSSanitizer
from fastapi import HTTPException

MAX_TEXT = 20000
TAGS = {'p', 'div', 'br', 'strong', 'b', 'em', 'i', 'u', 's', 'del', 'a', 'span',
        'ul', 'ol', 'li', 'blockquote', 'pre', 'code'}
COLOR = re.compile(r'color\s*:\s*(?:#[0-9a-f]{3,8}|rgba?\([\d\s.,%]+\))\s*;?\s*', re.I)


def attribute(tag, name, value):
    if tag == 'a' and name in ('href', 'title'):
        return True
    if tag in ('pre', 'code') and name == 'data-language':
        return bool(re.fullmatch(r'[A-Za-z0-9_+#.-]{1,24}', value))
    if tag == 'span' and name == 'style':
        return bool(COLOR.fullmatch(value))
    if tag == 'ol' and name == 'start':
        return bool(re.fullmatch(r'\d{1,6}', value))
    if tag == 'ul' and name == 'data-list-style':
        return value == 'dash'
    return False


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag == 'br':
            self.parts.append('\n')

    def handle_endtag(self, tag):
        if tag in ('p', 'div', 'li', 'pre', 'blockquote'):
            self.parts.append('\n')


def message_content(body, rich_body=''):
    if not isinstance(body, str) or not isinstance(rich_body, str) or len(rich_body) > 150000:
        raise HTTPException(400, 'This message is too large.')
    if rich_body:
        rich_body = bleach.clean(rich_body, tags=TAGS, attributes=attribute,
                                 protocols=['http', 'https', 'mailto'], strip=True,
                                 css_sanitizer=CSSSanitizer(allowed_css_properties=['color']))
        text = PlainText()
        text.feed(rich_body)
        body = ''.join(text.parts).strip()
        if not body:
            rich_body = ''
    body = body.strip()
    if len(body) > MAX_TEXT:
        raise HTTPException(400, f'Messages must be {MAX_TEXT:,} characters or fewer.')
    return body, rich_body


def preview_kind(name, header):
    extension = name.rsplit('.', 1)[-1].lower() if '.' in name else ''
    if header.startswith(b'%PDF-'):
        return 'pdf', 'application/pdf'
    video = {'mp4': 'video/mp4', 'webm': 'video/webm', 'mov': 'video/quicktime'}
    audio = {'mp3': 'audio/mpeg', 'wav': 'audio/wav', 'ogg': 'audio/ogg', 'm4a': 'audio/mp4', 'flac': 'audio/flac'}
    if extension in video:
        return 'video', video[extension]
    if extension in audio:
        return 'audio', audio[extension]
    if extension in {'txt', 'md', 'py', 'html', 'htm', 'svg', 'css', 'js', 'ts', 'tsx', 'jsx', 'json', 'csv', 'xml', 'yaml', 'yml', 'log', 'cpp', 'c', 'h', 'java', 'sh', 'sql', 'ino', 'rs', 'toml'}:
        return 'text', 'text/plain'
    return 'download', 'application/octet-stream'
