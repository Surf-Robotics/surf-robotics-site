from bs4 import BeautifulSoup

from app import page_editor, store
from app.db import get_db
from test_flask_site import website, csrf, login, png, post


def save(client, page, values):
    return client.post('/site-editor/pages/' + page, data={**values, 'csrf_token': csrf(client, '/site-editor')})


def field_for(app, page, original, kind='text'):
    with app.app_context():
        return next(field['key'] for field in page_editor.catalog(page)
                    if field['default'].strip() == original and field['kind'] == kind)


def test_template_field_identity_survives_copy_updates():
    page_editor.instrument('stable-test.html', '<main><p>Original text</p></main>')
    original = page_editor.FIELDS['stable-test.html'][0]['key']
    page_editor.instrument('stable-test.html', '<main><p>Revised text</p></main>')
    assert page_editor.FIELDS['stable-test.html'][0]['key'] == original


def test_page_copy_draft_preview_publish_and_escape(website):
    app, _, _ = website
    editor, visitor = app.test_client(), app.test_client()
    login(editor)
    key = field_for(app, 'sponsors', 'Help Us Build Something Bigger')
    assert editor.get('/site-editor/pages/sponsors').status_code == 200
    assert visitor.get('/site-editor/pages/sponsors').status_code == 302
    assert save(editor, 'sponsors', {'field__' + key:'Build <strong>Together</strong>', 'intent':'draft'}).status_code == 303
    assert b'Build &lt;strong&gt;Together&lt;/strong&gt;' in editor.get('/sponsors?page_preview=1').data
    assert b'Build &lt;strong&gt;Together&lt;/strong&gt;' in editor.get('/site-editor/pages/sponsors/preview').data
    assert visitor.get('/site-editor/pages/sponsors/preview').status_code == 302
    assert b'Help Us Build Something Bigger' in visitor.get('/sponsors?page_preview=1').data
    assert save(editor, 'sponsors', {'field__' + key:'Build <strong>Together</strong>', 'intent':'publish'}).status_code == 303
    assert b'Build &lt;strong&gt;Together&lt;/strong&gt;' in visitor.get('/sponsors').data


def test_browser_title_is_editable(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    with app.app_context():
        key = next(field['key'] for field in page_editor.catalog('sponsors') if field['tag'] == 'title')
    assert save(editor, 'sponsors', {'field__' + key:'Community partners', 'intent':'publish'}).status_code == 303
    page = BeautifulSoup(app.test_client().get('/sponsors').data, 'html.parser')
    assert page.title.get_text(strip=True) == 'Community partners | Surf Robotics'


def test_sections_can_be_reordered_hidden_and_added_without_removing_widgets(website):
    app, _, _ = website
    editor, visitor = app.test_client(), app.test_client()
    login(editor)
    page = BeautifulSoup(editor.get('/site-editor/pages/outreach').data, 'html.parser')
    keys = [element['value'] for element in page.select('#pageSections [name=section_order]')]
    assert len(keys) >= 3
    response = save(editor, 'outreach', {'section_order': [keys[1], 'cnew0', keys[0], *keys[2:]],
        'hidden_section': keys[0], 'section__cnew0__title':'New community section',
        'section__cnew0__body':'<p>Our new content</p><script>alert(1)</script>', 'intent':'publish'})
    assert response.status_code == 303
    html = visitor.get('/outreach').get_data(as_text=True)
    assert html.index('Learning Resources') < html.index('New community section')
    assert '<p>Our new content</p>' in html and '<script>alert(1)</script>' not in html
    assert 'id="cal-days"' in html  # Hidden widgets still initialize.
    soup = BeautifulSoup(html, 'html.parser')
    assert soup.select_one('#events[hidden]')


def test_existing_section_can_be_removed_and_restored(website):
    app, _, _ = website
    editor, visitor = app.test_client(), app.test_client()
    login(editor)
    html = visitor.get('/sponsors').get_data(as_text=True)
    sections = page_editor.sections_from_html(html).sections
    first = next(item['key'] for item in sections if 'Help Us Build Something Bigger' in html[item['start']:item['end']])
    assert save(editor, 'sponsors', {'section_order':[item['key'] for item in sections],
                                     'visibility__' + first:'remove', 'intent':'publish'}).status_code == 303
    removed = visitor.get('/sponsors').get_data(as_text=True)
    assert 'Help Us Build Something Bigger' not in removed
    assert 'Support free STEM workshops' in removed
    assert save(editor, 'sponsors', {'section_order':[item['key'] for item in sections],
                                     'visibility__' + first:'show', 'intent':'publish'}).status_code == 303
    assert b'Help Us Build Something Bigger' in visitor.get('/sponsors').data


def test_invalid_link_is_rejected(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    key = field_for(app, 'sponsors', '/outreach/reach-out', 'link')
    response = save(editor, 'sponsors', {'field__' + key:'javascript:alert(1)', 'intent':'publish'})
    assert response.status_code == 400


def test_video_embed_accepts_only_safe_youtube_urls(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    with app.app_context():
        key = next(field['key'] for field in page_editor.catalog('live-media') if field['kind'] == 'embed')
    assert save(editor, 'live-media', {'field__' + key:'https://example.org/embed/ABCDEFGHIJK', 'intent':'publish'}).status_code == 400
    assert save(editor, 'live-media', {'field__' + key:'https://www.youtube-nocookie.com/embed/ABCDEFGHIJK?start=10', 'intent':'publish'}).status_code == 303
    page = BeautifulSoup(app.test_client().get('/live-media').data, 'html.parser')
    assert page.select_one('iframe')['src'] == 'https://www.youtube-nocookie.com/embed/ABCDEFGHIJK?start=10'


def test_error_page_copy_can_be_edited_without_changing_status(website):
    app, _, _ = website
    editor, visitor = app.test_client(), app.test_client()
    login(editor)
    key = field_for(app, 'error', 'Page not found')
    assert save(editor, 'error', {'field__' + key:'We could not find that page', 'intent':'publish'}).status_code == 303
    response = visitor.get('/does-not-exist')
    assert response.status_code == 404
    assert b'We could not find that page' in response.data


def test_python_rendered_form_copy_is_editable(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    key = field_for(app, 'materials-request', 'Vendor or store')
    assert save(editor, 'materials-request', {'field__' + key:'Supplier name', 'intent':'publish'}).status_code == 303
    html = editor.get('/materials/request').get_data(as_text=True)
    assert 'Supplier name<input name="vendor"' in html
    assert 'name="email"' in html and 'action="/submit-material"' in html


def test_python_rendered_page_copy_and_paginated_posts_are_editable(website):
    app, _, _ = website
    editor, visitor = app.test_client(), app.test_client()
    login(editor)
    for page, original, replacement, path in [
        ('home', 'From the team', 'Team journal', '/'),
        ('season', 'The Challenge', 'Our challenge', '/season'),
        ('blog', 'Read more', 'Continue reading', '/blog'),
    ]:
        key = field_for(app, page, original)
        assert save(editor, page, {'field__' + key:replacement, 'intent':'publish'}).status_code == 303
        assert replacement.encode() in visitor.get(path).data
    assert b'Continue reading' in visitor.get('/api/blog/posts?offset=0').data


def test_outreach_questions_can_be_added_removed_and_reordered(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    with app.app_context():
        forms = store.setting('forms', {})
        note = store.setting('response_note', '')
    data = {'response_note': note, 'questions_present__reach-out':'1'}
    for kind, form in forms.items():
        for part in ('title', 'subtitle', 'note'):
            data[kind + '__' + part] = form.get(part, '')
    data.update({
        'question__reach-out__1__name':'email', 'question__reach-out__1__label':'Your email',
        'question__reach-out__1__type':'email', 'question__reach-out__1__required':'1',
        'question__reach-out__0__name':'', 'question__reach-out__0__label':'Preferred time',
        'question__reach-out__0__type':'text', 'question__reach-out__0__required':'1',
    })
    data['csrf_token'] = csrf(editor, '/site-editor/forms')
    assert editor.post('/site-editor/forms', data=data).status_code == 302
    with app.app_context():
        questions = store.setting('forms')['reach-out']['questions']
    assert [q['label'] for q in questions] == ['Your email', 'Preferred time']
    new_name = questions[1]['name']
    public = app.test_client()
    html = public.get('/outreach/reach-out').get_data(as_text=True)
    assert html.index('Your email') < html.index('Preferred time')
    response = public.post('/submit-outreach', data={'csrf_token':csrf(public, '/outreach/reach-out'),
        'kind':'reach-out', 'email':'parent@example.org', new_name:'Afternoon'})
    assert response.status_code == 302
    with app.app_context():
        assert store.records('outreach_responses')[0]['answers'][new_name] == 'Afternoon'
    data['question__reach-out__1__required'] = ''
    data['csrf_token'] = csrf(editor, '/site-editor/forms')
    assert editor.post('/site-editor/forms', data=data).status_code == 400


def test_nested_workshop_sections_can_be_reordered(website, monkeypatch):
    from app import reminders, workshops
    app, _, _ = website
    monkeypatch.setattr(reminders, 'mail_enabled', lambda: True)
    monkeypatch.setattr(workshops, 'today', lambda: '2026-12-21')
    editor, visitor = app.test_client(), app.test_client()
    login(editor)
    html = visitor.get('/workshops/register').get_data(as_text=True)
    sections = page_editor.sections_from_html(html).sections
    assert len(sections) == 2 and sections[0]['group'] == sections[1]['group']
    order = [sections[1]['key'], 'cnew0', sections[0]['key']]
    assert save(editor, 'workshop-signup', {'section_order':order, 'section__cnew0__title':'More information', 'intent':'publish'}).status_code == 303
    soup = BeautifulSoup(visitor.get('/workshops/register').data, 'html.parser')
    assert [section.get('class', [])[0] for section in soup.select('.workshop-layout > section')] == ['workshop-panel', 'section', 'calendar-panel']
    assert soup.select_one('select[name=event_id]') and soup.select_one('#signup-cal-days')


def test_nested_sections_remain_attached_when_parent_is_reordered(website):
    app, _, _ = website
    editor, visitor = app.test_client(), app.test_client()
    login(editor)
    html = visitor.get('/outreach').get_data(as_text=True)
    parsed = page_editor.sections_from_html(html)
    impact = next(section for section in parsed.sections if 'id="impact"' in html[section['start']:section['open_end']])
    roots = [section for section in parsed.sections if section['group'] == 'root']
    order = [section['key'] for section in reversed(roots)] + [impact['key']]
    assert save(editor, 'outreach', {'section_order':order, 'hidden_section':impact['key'], 'intent':'publish'}).status_code == 303
    page = BeautifulSoup(visitor.get('/outreach').data, 'html.parser')
    assert page.select_one('#past #impact[hidden]')
    assert len(page.select('#past #impact')) == 1
    assert page.select_one('#events #cal-days')


def test_section_media_is_private_until_published_and_cannot_be_deleted_while_used(website):
    app, _, _ = website
    editor, visitor = app.test_client(), app.test_client()
    login(editor)
    assert post(editor, '/media-library', {'media':(png(), 'page-photo.png')}, content_type='multipart/form-data').status_code == 302
    with app.app_context():
        ident = get_db().execute("SELECT id FROM assets WHERE name='page-photo.png'").fetchone()[0]
    data = {'section_order':['cnew0'], 'section__cnew0__title':'Photo', 'section__cnew0__asset':ident, 'intent':'draft'}
    assert save(editor, 'sponsors', data).status_code == 303
    assert visitor.get('/media/' + ident).status_code == 404
    data['intent'] = 'publish'
    assert save(editor, 'sponsors', data).status_code == 303
    assert visitor.get('/media/' + ident).status_code == 200
    assert post(editor, '/media-library/delete', {'id':ident}).status_code == 400
    assert save(editor, 'sponsors', {'intent':'publish'}).status_code == 303
    assert visitor.get('/media/' + ident).status_code == 404


def test_workshop_accounts_cannot_change_page_content(website):
    app, _, _ = website
    participant = app.test_client()
    with app.app_context():
        get_db().execute("INSERT INTO workshop_accounts(id,email,email_hash,password_hash,created_at) VALUES('family','family@example.org','hash','unused',0)")
    with participant.session_transaction() as state:
        state['workshop_user_id'] = 'family'
        state['workshop_user_version'] = 0
    assert participant.get('/site-editor/pages/sponsors').status_code == 302
    token = csrf(participant, '/workshops/account')
    assert participant.post('/site-editor/pages/sponsors', data={'csrf_token':token, 'intent':'publish'}).status_code == 302


def test_hidden_robot_section_stays_with_its_record_after_reordering(website):
    app, _, _ = website
    editor, visitor = app.test_client(), app.test_client()
    login(editor)
    original = visitor.get('/robot').get_data(as_text=True)
    soup = BeautifulSoup(original, 'html.parser')
    first_id = soup.select_one('.robot-version')['data-cms-section']
    sections = page_editor.sections_from_html(original).sections
    assert save(editor, 'robot', {'section_order':[s['key'] for s in sections],
                                  'hidden_section':sections[0]['key'], 'intent':'publish'}).status_code == 303
    with app.app_context():
        robots = store.records('robots')
        store.save_records('robots', list(reversed(robots)))
    updated = BeautifulSoup(visitor.get('/robot').data, 'html.parser')
    assert updated.select_one(f'[data-cms-section="{first_id}"]').has_attr('hidden')
    assert len(updated.select('.robot-version[hidden]')) == 1


def test_page_section_identity_survives_structured_editor_reorder(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    initial = {'title':'Member space', 'block__0__title':'First section', 'block__0__body':'First body',
               'block__1__title':'Second section', 'block__1__body':'Second body', 'intent':'publish'}
    assert post(editor, '/pages/team/edit', initial).status_code == 302
    with app.app_context():
        first, second = store.page('team', False)['blocks']
    html = editor.get('/team').get_data(as_text=True)
    sections = page_editor.sections_from_html(html).sections
    first_section = next(section for section in sections if f'data-cms-section="{first["id"]}"' in html[section['start']:section['open_end']])
    assert save(editor, 'team', {'section_order':[item['key'] for item in sections],
                                 'hidden_section':first_section['key'], 'intent':'publish'}).status_code == 303
    reordered = {'title':'Member space', 'block__0__id':second['id'], 'block__0__title':'Second section', 'block__0__body':'Second body',
                 'block__1__id':first['id'], 'block__1__title':'First section', 'block__1__body':'First body', 'intent':'publish'}
    assert post(editor, '/pages/team/edit', reordered).status_code == 302
    page = BeautifulSoup(editor.get('/team').data, 'html.parser')
    assert page.select_one(f'[data-cms-section="{first["id"]}"]').has_attr('hidden')
    assert not page.select_one(f'[data-cms-section="{second["id"]}"]').has_attr('hidden')


def test_all_page_editors_and_previews_are_available(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    for page in page_editor.PAGES:
        assert editor.get('/site-editor/pages/' + page).status_code == 200, page
        assert editor.get('/site-editor/pages/' + page + '/preview').status_code == 200, page


def test_page_editor_works_in_combined_website_and_chat_service(website):
    from fastapi.testclient import TestClient
    from surf_chat import attach_chat
    app, _, _ = website
    combined = attach_chat(app)
    editor = app.test_client()
    login(editor)
    cookie = editor.get_cookie('surf_session').value
    with TestClient(combined) as client:
        client.cookies.set('surf_session', cookie)
        response = client.get('/site-editor/pages/sponsors')
        assert response.status_code == 200
        assert b'Help Us Build Something Bigger' in response.content
