"""Structured page editing, navigation settings, and the media library."""
import json
import os
import re
import uuid
import urllib.error
import urllib.request
from copy import deepcopy
from urllib.parse import quote, urlsplit, unquote
from pathlib import Path
import bleach
from bs4 import BeautifulSoup
from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request
from . import activity, store, showcase, reminders
from .auth import member_required
from .db import get_db
from .image_optimization import cached_photos
from .media import save_upload

bp=Blueprint('content',__name__)
DEFAULT_NAV = [
    dict(label=label, url=url, visible=True, season_label=url == '/season')
    for label, url in [
        ('Home', '/'), ('About Us', '/about'), ('Season', '/season'), ('Robot', '/robot'),
        ('Live & Media', '/live-media'), ('Blog', '/blog'), ('Outreach', '/outreach'),
        ('Sponsors', '/sponsors'), ('Members Only', '/team'),
    ]
]


def site_navigation():
    items = [dict(entry) for entry in store.setting('navigation', DEFAULT_NAV)]
    shortcuts = {'Outreach': '/outreach', 'Live & Media': '/live-media', 'Sponsors': '/sponsors'}
    for item in items:
        if item['url'].split('#', 1)[0] == '/outreach':
            item['url'] = shortcuts.get(item['label'], item['url'])

    # Upgrade only the old public menu. Preserve hidden entries and later editor choices.
    indices = [i for i, item in enumerate(items)
               if item.get('visible', True) and item['url'].rstrip('/').lower() != '/ai']
    old_order = ['/', '/about', '/season', '/robot', '/outreach', '/live-media',
                 '/sponsors', '/blog', '/team']
    if [items[i]['url'] for i in indices] == old_order and not store.setting('navigation_order_saved', False):
        by_url = {items[i]['url']: items[i] for i in indices}
        for i, default in zip(indices, DEFAULT_NAV):
            items[i] = by_url[default['url']]
    return items


PAGE_NAMES={'home':'Home','about':'About Us','season':'Season','outreach':'Outreach','robot':'Robot page heading','blog':'Blog page heading','team':'Members Only','ai':'AI'}


# The original combined page predates the separate Sponsors and Live & Media routes.
# Keep that page in the editor so the team can switch back without losing its copy.
def outreach_layout(page):
    if page.get('layout') in ('programs', 'custom'):
        return page['layout']
    if page.get('title') == 'Outreach & Sponsors':
        return 'programs'
    return 'custom'


def safe_url(value, navigation=False):
    value=value.strip()
    if not value: return ''
    if any(ord(c)<32 for c in value) or '\\' in value: raise ValueError('Use a valid website link.')
    parsed=urlsplit(value)
    destination_path = unquote(parsed.path).lower().rstrip('/')
    if navigation and (destination_path == '/admin' or destination_path.startswith('/admin/') or 'admin-password-setter' in destination_path):
        raise ValueError('Administration is kept separate from website navigation.')
    if value.startswith('/') and not value.startswith('//') and not any(p in ('.','..') for p in parsed.path.split('/')): return value
    if parsed.scheme=='https' and parsed.netloc and not parsed.username and not parsed.password: return value
    if parsed.scheme=='mailto' and '@' in parsed.path: return value
    raise ValueError('Use an HTTPS link or a site path beginning with /.')


def _photo_link_parts(element):
    """Split an element into photo and non-photo parts, keeping their order."""
    for child in list(element.contents):
        child.extract()
        name = getattr(child, 'name', None)
        if name == 'img' or (name == 'picture' and child.find('img')):
            yield True, child
        elif name and child.find('img'):
            for is_photo, part in _photo_link_parts(child):
                if name == 'a' and is_photo:
                    yield True, part
                    continue
                wrapper = deepcopy(child)
                wrapper.clear()
                wrapper.append(part)
                yield is_photo, wrapper
        else:
            yield False, child


def _unwrap_photo_links(soup):
    changed = False
    created_links = []
    for link in soup.find_all('a'):
        if link.find('img'):
            changed = True
            parts = list(_photo_link_parts(link))
            text_link = None
            for is_photo, part in parts:
                if is_photo:
                    text_link = None
                    link.insert_before(part)
                else:
                    if text_link is None:
                        text_link = deepcopy(link)
                        text_link.clear()
                        link.insert_before(text_link)
                        created_links.append(text_link)
                    text_link.append(part)
            link.decompose()
    for link in created_links:
        if not link.get_text(strip=True) and not link.find(True):
            link.unwrap()
    return changed


@bp.app_template_filter('without_photo_links')
def without_photo_links(value):
    """Display previously saved photos without making them links."""
    value = str(value or '')
    if '<a' not in value.lower() or '<img' not in value.lower():
        return value
    soup = BeautifulSoup(value, 'html.parser')
    return str(soup) if _unwrap_photo_links(soup) else value


def clean_html(value):
    soup=BeautifulSoup(value,'html.parser')
    for element in soup.select('script,style,iframe,object,embed,form,input,button,textarea,select'):
        element.decompose()
    _unwrap_photo_links(soup)
    for tag in soup.find_all(True):
        for attr in ('href','src'):
            if tag.get(attr):
                candidate=tag[attr]
                if not candidate.startswith(('/','#','https:','mailto:','http:','data:')): candidate='/'+candidate
                try: tag[attr]=safe_url(candidate)
                except ValueError: del tag[attr]
    return bleach.clean(str(soup), tags=['p','br','strong','em','b','i','u','s','a','ul','ol','li','blockquote','h2','h3','h4','div','span','figure','figcaption','img','video','source','table','thead','tbody','tr','td','th','hr'],attributes={'*':['class'],'a':['href','title'],'img':['src','alt','loading'],'video':['src','controls','preload','poster'],'source':['src','type'],'td':['colspan'],'th':['scope','colspan']},protocols=['https','mailto'],strip=True)


def assets(): return [dict(row) for row in get_db().execute('SELECT assets.*, (SELECT COUNT(*) FROM asset_links WHERE asset_id=assets.id) AS uses FROM assets ORDER BY created_at DESC')]


@bp.get('/site-editor')
@member_required
def dashboard():
    from .page_editor import PAGES
    return render_template('cms-dashboard.html', page_names=PAGE_NAMES, editable_pages=PAGES)


@bp.route('/pages/<slug>/edit',methods=['GET','POST'])
@bp.route('/outreach/edit',methods=['GET','POST'],defaults={'slug':'outreach'})
@bp.route('/team/edit',methods=['GET','POST'],defaults={'slug':'team'})
@bp.route('/ai/edit',methods=['GET','POST'],defaults={'slug':'ai'})
@member_required
def edit_page(slug):
    if slug not in {'outreach','team','blog','robot','ai'}: abort(404)
    if request.method == 'GET':
        page = store.page(slug, True)
        if slug == 'outreach':
            page['layout'] = outreach_layout(page)
        return render_template('cms-editor.html', slug=slug, name=PAGE_NAMES[slug], page=page, assets=assets())
    form=request.form
    data={field:form.get(field,'').strip() for field in ('title','eyebrow','intro')}
    if not data['title'] or len(data['title'])>200 or len(data['eyebrow'])>120 or len(data['intro'])>4000:
        raise ValueError('Enter a page title and keep the introduction under 4,000 characters.')
    if slug == 'outreach':
        data['layout'] = 'programs' if form.get('layout') == 'programs' else 'custom'
    data['blocks']=[]
    indices=list(dict.fromkeys(re.findall(r'block__(\d+)__', ' '.join(form.keys()))))
    if len(indices)>100: raise ValueError('Use no more than 100 sections.')
    block_ids = set()
    for index in indices:
        prefix='block__'+index+'__'
        body=form.get(prefix+'body','')
        title=form.get(prefix+'title','').strip()
        if len(body)>100000 or len(title)>200: raise ValueError('A section is too long.')
        block_id = form.get(prefix+'id', '')
        if not re.fullmatch(r'[a-f0-9]{32}', block_id) or block_id in block_ids:
            block_id = uuid.uuid4().hex
        block_ids.add(block_id)
        block={'id':block_id,'title':title,'body':clean_html(body),'tone':'sand' if form.get(prefix+'tone')=='sand' else 'default','media':[]}
        ident=form.get(prefix+'asset','')
        if ident:
            asset=get_db().execute('SELECT * FROM assets WHERE id=?',(ident,)).fetchone()
            if not asset: raise ValueError('The selected media no longer exists.')
            block['media']=[{'url':'/media/'+ident,'type':asset['mime'],'name':asset['name']}]
        data['blocks'].append(block)
    if slug=='ai':
        data['prompts']=[]
        for index in range(10):
            label=form.get(f'prompt_{index}_label','').strip()
            prompt=form.get(f'prompt_{index}_text','').strip()
            if len(label)>100 or len(prompt)>1000: raise ValueError('A suggested prompt is too long.')
            if label and prompt: data['prompts'].append({'label':label,'prompt':prompt})
    is_draft=form.get('intent')=='draft'
    store.save_page(slug,data,draft=is_draft)
    if slug=='outreach' and not is_draft:
        store.set_setting('outreach_cms_published',True)
    activity.record('page_draft_saved' if is_draft else 'page_published', data['title'])
    flash('Draft saved.' if form.get('intent')=='draft' else 'Page published.')
    return redirect('/pages/'+slug+'/edit')


@bp.route('/site-editor/settings',methods=['GET','POST'])
@member_required
def settings():
    if request.method=='GET':
        return render_template('cms-settings.html',items=site_navigation(),reminder_counts=reminders.counts(),event=store.setting('broadcast', showcase.DEFAULT_EVENT),footer_data=store.setting('footer',{'brand':'SURF ROBOTICS','description':'FTC Team · Coastal California','copyright':'© Surf Robotics.'}))
    items=[]
    indices=list(dict.fromkeys(re.findall(r'nav__(\d+)__',' '.join(request.form.keys()))))
    if len(indices)>12: raise ValueError('Use no more than 12 navigation links.')
    for index in indices:
        prefix='nav__'+index+'__'
        label=request.form.get(prefix+'label','').strip()
        url=safe_url(request.form.get(prefix+'url',''),navigation=True)
        if not label or len(label)>60 or not url: raise ValueError('Each navigation link needs a label and destination.')
        items.append({'label':label,'url':url,'visible':request.form.get(prefix+'visible')=='1','season_label':request.form.get(prefix+'season_label')=='1'})
    if not any(item['url']=='/team' and item['visible'] for item in items): raise ValueError('Keep a visible Members Only link so members can sign in.')
    footer={key:request.form.get('footer_'+key,'').strip() for key in ('brand','description','copyright')}
    if any(len(value)>1000 for value in footer.values()): raise ValueError('Footer text is too long.')
    if 'event_name' in request.form:
        store.set_setting('broadcast', showcase.event_fields(request.form))
    store.set_setting('navigation',items)
    store.set_setting('navigation_order_saved', True)
    store.set_setting('footer',footer)
    activity.record('navigation_updated', 'Navigation and footer')
    flash('Navigation and footer saved.')
    return redirect('/site-editor/settings')


@bp.route('/site-editor/forms',methods=['GET','POST'])
@member_required
def forms_settings():
    from outreach_forms import FORMS, RESPONSE_NOTE
    forms=deepcopy(store.setting('forms',FORMS))
    if request.method=='GET': return render_template('cms-forms.html',forms=forms,note=store.setting('response_note',RESPONSE_NOTE))
    for kind,form in forms.items():
        for key in ('title','subtitle','note'):
            value=request.form.get(kind+'__'+key,'').strip()
            if len(value)>2000: raise ValueError('Form text is too long.')
            form[key]=value
        if not form['title']: raise ValueError('Each form needs a title.')
        if request.form.get('questions_present__' + kind) == '1':
            pattern = re.compile(r'^question__' + re.escape(kind) + r'__(\d+)__label$')
            indices = [match.group(1) for name in request.form for match in [pattern.fullmatch(name)] if match]
            if len(indices) > 30:
                raise ValueError('Use no more than 30 questions per form.')
            questions, used = [], set()
            for index in indices:
                prefix = f'question__{kind}__{index}__'
                name = request.form.get(prefix + 'name', '').strip() or 'q_' + uuid.uuid4().hex[:12]
                label = request.form.get(prefix + 'label', '').strip()
                typ = request.form.get(prefix + 'type', '')
                if (not re.fullmatch(r'[a-z][a-z0-9_]{0,49}', name) or name in {'website', 'kind', 'csrf_token'}
                        or name in used or not label or len(label) > 200
                        or typ not in {'text', 'email', 'textarea', 'checkbox', 'radio'}):
                    raise ValueError('Check each question label, type, and unique identifier.')
                used.add(name)
                question = {'name': name, 'label': label, 'type': typ, 'required': request.form.get(prefix + 'required') == '1'}
                if typ in {'checkbox', 'radio'}:
                    options = [value.strip() for value in request.form.get(prefix + 'options', '').splitlines() if value.strip()]
                    if not options or len(options) > 30 or len(set(options)) != len(options) or any(len(value) > 200 for value in options):
                        raise ValueError('Choice questions need up to 30 distinct options of 200 characters or fewer.')
                    question['options'] = options
                questions.append(question)
            if any(name + '_other' in used for name in used):
                raise ValueError('Question identifiers cannot conflict with an Other answer.')
            if not any(q['type'] == 'email' and q['required'] for q in questions):
                raise ValueError('Keep a required email question so the team can reply.')
            form['questions'] = questions
    note=request.form.get('response_note','').strip()
    if not note or len(note)>2000: raise ValueError('Enter a response message of up to 2,000 characters.')
    store.set_setting('forms',forms)
    store.set_setting('response_note',note)
    activity.record('outreach_forms_updated', 'Outreach forms')
    flash('Form text saved.')
    return redirect('/site-editor/forms')


@bp.route('/media-library',methods=['GET','POST'])
@member_required
def media_library():
    if request.method=='GET': return render_template('media-library.html',assets=assets())
    files=[file for file in request.files.getlist('media') if file.filename]
    if not files: raise ValueError('Choose a photo, video, or document to upload.')
    for file in files: save_upload(file)
    activity.record('media_uploaded', f'{len(files)} file(s)')
    flash('Media uploaded. Select it in a page editor to publish it.')
    return redirect('/media-library')


@bp.post('/media-library/delete')
@member_required
def delete_asset():
    ident=request.form.get('id','')
    db=get_db()
    row=db.execute('SELECT * FROM assets WHERE id=?',(ident,)).fetchone()
    if not row: abort(404)
    if row['legacy_public'] or db.execute('SELECT 1 FROM asset_links WHERE asset_id=?',(ident,)).fetchone():
        raise ValueError('This media is used by the website. Remove its references before deleting it.')
    db.execute('DELETE FROM assets WHERE id=?',(ident,))
    activity.record('media_deleted', row['name'])
    g.setdefault('delete_after_commit',[]).append(Path(current_app.config['DATA_DIR'])/row['path'])
    g.delete_after_commit.extend(cached_photos(current_app.config['DATA_DIR'], ident))
    flash('Unused media deleted.')
    return redirect('/media-library')


@bp.get('/AI')
@bp.get('/AI.html')
@bp.get('/ai')
def ai_page(): return render_template('AI.html',ai=store.page('ai'))


@bp.post('/api/ai')
@member_required
def ai_request():
    if request.content_length and request.content_length>32000: abort(413)
    key=os.environ.get('GEMINI_API_KEY','')
    model=os.environ.get('GEMINI_MODEL','')
    if not key or not model: return {'error':'Surf AI is not available yet.'},503
    data=request.get_json(silent=True)
    if not isinstance(data,dict): abort(400)
    history=data.get('contents')
    if not isinstance(history,list) or not 1<=len(history)<=30: abort(400)
    for message in history:
        if not isinstance(message,dict) or message.get('role') not in ('user','model') or not isinstance(message.get('parts'),list): abort(400)
        if any(not isinstance(part,dict) or not isinstance(part.get('text'),str) or len(part['text'])>8000 for part in message['parts']): abort(400)
    api_request=urllib.request.Request('https://generativelanguage.googleapis.com/v1beta/models/'+quote(model,safe='')+':generateContent',data=json.dumps({'contents':history}).encode(),headers={'Content-Type':'application/json','x-goog-api-key':key})
    try:
        with urllib.request.urlopen(api_request,timeout=30) as response:
            return json.loads(response.read(2*1024*1024))
    except (urllib.error.URLError,ValueError):
        return {'error':'Surf AI is temporarily unavailable. Please try again later.'},502
