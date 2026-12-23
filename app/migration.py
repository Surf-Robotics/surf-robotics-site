"""One-time, transactional import of the original site and JSON files."""
import hashlib
import json
import mimetypes
import os
import shutil
import uuid
from pathlib import Path
from urllib.parse import unquote, quote
from bs4 import BeautifulSoup
from flask import current_app
from outreach_forms import FORMS, RESPONSE_NOTE
from . import db, store


def read_json(path, default):
    return json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else default


def import_legacy(source):
    source = Path(source).resolve()
    destination = Path(current_app.config['DATA_DIR'])
    copied = []
    with db.storage_lock():
        connection = db.get_db()
        previous = connection.execute("SELECT report FROM import_runs WHERE source='legacy-v1'").fetchone()
        if previous:
            return dict(json.loads(previous[0]), already_imported=True)
        if any(connection.execute(f'SELECT 1 FROM {table} LIMIT 1').fetchone() for table in ('posts','users','pages','materials')):
            raise ValueError('Import requires an empty content database. Existing website data was left intact.')
        required = ['blog_posts.json','robots.json','season_data.json','home_data.json','about_data.json','outreach.html','team.html','AI.html']
        if any(not (source / name).is_file() for name in required):
            raise ValueError('Choose the original website directory containing the JSON data and HTML pages.')
        connection.execute('BEGIN IMMEDIATE')
        try:
            aliases = {}
            extensions = {'.jpg','.jpeg','.png','.gif','.webp','.mp4','.webm','.mov','.pdf'}
            media_files = [p for p in source.iterdir() if p.is_file() and p.suffix.lower() in extensions]
            if (source / 'uploads').exists():
                media_files.extend(p for p in (source / 'uploads').rglob('*') if p.is_file() and p.suffix.lower() in extensions)
            for path in media_files:
                checksum = hashlib.sha256(path.read_bytes()).hexdigest()
                row = connection.execute('SELECT id FROM assets WHERE checksum=?', (checksum,)).fetchone()
                ident = row[0] if row else uuid.uuid4().hex
                if not row:
                    mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
                    category = 'images' if mime.startswith('image/') else 'videos' if mime.startswith('video/') else 'documents'
                    relative = f'assets/{category}/{ident}{path.suffix.lower()}'
                    target = destination / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, target)
                    copied.append(target)
                    connection.execute('INSERT INTO assets(id,path,name,mime,size,checksum,legacy_public) VALUES(?,?,?,?,?,?,1)', (ident,relative,path.name,mime,path.stat().st_size,checksum))
                url = '/' + path.relative_to(source).as_posix()
                connection.execute('INSERT INTO asset_aliases VALUES(?,?)', (url,ident))
                aliases[url] = '/media/' + ident

            def rewrite(value):
                if isinstance(value, dict): return {key:rewrite(item) for key,item in value.items()}
                if isinstance(value, list): return [rewrite(item) for item in value]
                if isinstance(value, str):
                    if unquote(value) in aliases: return aliases[unquote(value)]
                    for old,new in aliases.items():
                        value = value.replace('"'+old+'"', '"'+new+'"').replace('"'+old.lstrip('/')+'"', '"'+new+'"')
                        value = value.replace('"'+quote(old)+'"', '"'+new+'"')
                    value = value.replace('https://www.surfbots.org/whiteboard','/whiteboard')
                return value

            report = {}
            for filename, table in [('blog_posts.json','posts'),('robots.json','robots'),('.private/materials_spreadsheet.json','materials'),('.private/outreach_responses.json','outreach_responses')]:
                values = read_json(source / filename, [])
                if isinstance(values, dict): values = values['rows']
                values = rewrite(values)
                for item in values:
                    item.setdefault('id', uuid.uuid4().hex)
                store.save_records(table, values)
                report[table] = len(values)
            accounts = read_json(source / '.private/member_accounts.json', [])
            for account in accounts:
                if not account.get('email_hash') and account.get('email'):
                    account['email_hash'] = hashlib.sha256(account['email'].strip().lower().encode()).hexdigest()
            store.save_accounts(accounts)
            report['users'] = len(accounts)
            for slug, filename in [('home','home_data.json'),('about','about_data.json')]:
                store.save_page(slug, rewrite(read_json(source / filename, {})))
            store.save_season(rewrite(read_json(source / 'season_data.json', {})), ident='legacy-season')
            from .content import clean_html, DEFAULT_NAV
            for slug, filename in [('outreach','outreach.html'),('team','team.html')]:
                soup = BeautifulSoup((source / filename).read_text(encoding='utf-8'), 'html.parser')
                hero = soup.select_one('header.page-hero')
                title = hero.h1.get_text(' ', strip=True) if hero and hero.h1 else slug.title()
                blocks = []
                for section in soup.select('main > section'):
                    heading = section.find('h2')
                    heading_text = heading.get_text(' ', strip=True) if heading else ''
                    if heading: heading.decompose()
                    blocks.append({'title':heading_text, 'body':clean_html(rewrite(section.decode_contents())), 'tone':'sand' if 'section-sand' in section.get('class',[]) else 'default', 'media':[]})
                if slug == 'team':
                    blocks.insert(2, {'title':'Website pages and media', 'body':'<p>Edit page content, navigation, footer, seasons, and uploaded media.</p><p><a class="btn btn-primary" href="/site-editor">Open website editor</a> <a class="btn btn-primary" href="/media-library">Media library</a></p>', 'tone':'default','media':[]})
                store.save_page(slug, {'title':title, 'eyebrow':'SURF ROBOTICS', 'intro':'', 'blocks':blocks})
            for slug, filename in [('blog','blog.html'),('robot','robot.html')]:
                soup = BeautifulSoup((source / filename).read_text(encoding='utf-8'),'html.parser')
                header = soup.find('header')
                title = header.h1.get_text(' ',strip=True) if header and header.h1 else slug.title()
                store.save_page(slug, {'title':title,'eyebrow':'SURF ROBOTICS','intro':'','blocks':[]})
            soup = BeautifulSoup((source / 'AI.html').read_text(encoding='utf-8'), 'html.parser')
            store.save_page('ai', {'title':soup.h1.get_text(' ',strip=True), 'eyebrow':'Explore & Learn','intro':soup.select_one('.ai-hero p:last-child').get_text(' ',strip=True), 'prompts':[{'label':b.get_text(' ',strip=True),'prompt':b['data-prompt']} for b in soup.select('[data-prompt]')], 'blocks':[]})
            store.set_setting('navigation', DEFAULT_NAV)
            store.set_setting('forms', FORMS)
            store.set_setting('response_note', RESPONSE_NOTE)
            settings = read_json(source / '.private/site_secrets.json', {})
            admin_hash = os.environ.get('SURF_ADMIN_PASSWORD_HASH') or settings.get('admin_password_hash')
            if admin_hash:
                connection.execute('INSERT OR IGNORE INTO administrators(id,password_hash) VALUES(1,?)', (admin_hash,))
            report['assets'] = connection.execute('SELECT COUNT(*) FROM assets').fetchone()[0]
            report['pages'] = connection.execute('SELECT COUNT(*) FROM pages').fetchone()[0]
            report['seasons'] = connection.execute('SELECT COUNT(*) FROM seasons').fetchone()[0]
            connection.execute('INSERT INTO import_runs(source,report) VALUES(?,?)', ('legacy-v1', store.encode(report)))
            if connection.execute('PRAGMA foreign_key_check').fetchone():
                raise ValueError('Imported data failed its relationship check.')
            connection.commit()
            return report
        except Exception:
            connection.rollback()
            for path in copied:
                path.unlink(missing_ok=True)
            raise
