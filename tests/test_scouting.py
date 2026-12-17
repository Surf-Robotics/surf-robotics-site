import copy
import json
import time

import pytest
from bs4 import BeautifulSoup

from app import create_app
from app.db import get_db
from app.scouting import DEFAULT_QUESTIONS, dashboard, responses, summarize
from test_flask_site import website, login, post, csrf


def create_group(client, title='Qualifier scouting', event_date='2026-12-16'):
    response = post(client, '/scouting/groups', {'title': title, 'event_date': event_date})
    assert response.status_code == 302
    return response.location.split('/')[-2]


def start(client, ident):
    response = post(client, f'/scouting/groups/{ident}/handoff')
    assert response.status_code == 303
    assert response.location == '/scouting/fill'
    page = client.get(response.location)
    assert page.status_code == 200
    soup = BeautifulSoup(page.data, 'html.parser')
    return {'csrf_token': soup.select_one('meta[name="csrf-token"]')['content'],
            'submission': soup.select_one('[name=submission]')['value'],
            'revision': soup.select_one('[name=revision]')['value']}


def answers(tokens, **extra):
    return dict(tokens, team_number='037182', team_name='SURF Robotics', auto_tips='4', teleop_tips='12',
                flower_intake='Yes', used_cad='Yes', game_pieces='Both',
                autonomous_description='Two starting positions; reliably scores four tips.', auto_rating='4',
                comments='<script>alert("escaped")</script>', **extra)


def test_scouting_handoff_revokes_membership_and_limits_access(website):
    app, _, _ = website
    client = app.test_client()
    login(client)
    ident = create_group(client)
    old_cookie = client.get_cookie('surf_session').value
    tokens = start(client, ident)
    with client.session_transaction() as state:
        assert 'user_id' not in state and 'admin_version' not in state
        assert 'remember_device' not in state
        assert state['scouting_handoff']
    assert b'Enter fullscreen and begin' in client.get('/scouting/fill').data
    assert b'nav-logo' not in client.get('/scouting/fill').data
    assert b'Overall results' not in client.get('/team').data
    assert client.get('/api/member-session').status_code == 401
    assert client.get(f'/scouting/groups/{ident}').status_code == 302
    assert client.get(f'/scouting/groups/{ident}/edit').status_code == 302
    assert client.get('/team/outreach').status_code == 302
    assert client.get('/team/outreach/scouting').status_code == 302
    assert client.post(f'/scouting/groups/{ident}/delete', data={'csrf_token': tokens['csrf_token']}).status_code == 302
    assert client.post('/scouting/fill', data=answers(tokens)).status_code == 200
    replay = app.test_client()
    replay.set_cookie('surf_session', old_cookie)
    assert replay.get('/api/member-session').status_code == 401
    anonymous = app.test_client()
    assert anonymous.get('/scouting/fill').status_code == 403
    assert anonymous.get(f'/scouting/groups/{ident}').status_code == 302
    assert anonymous.post('/scouting/fill', data=answers(tokens)).status_code == 400
    assert client.post('/scouting/fill', data=answers(tokens), headers={'Origin': 'https://evil.example'}).status_code == 403
    assert 'no-store' in client.get('/scouting/fill').headers['Cache-Control']
    assert client.post('/scouting/handoff/end', data={'csrf_token': tokens['csrf_token']}).status_code == 200
    assert client.get('/scouting/fill').status_code == 403
    assert client.post('/scouting/fill', data=answers(tokens)).status_code == 403
    login(client)
    assert client.get('/api/member-session').status_code == 200


@pytest.mark.parametrize('field,value', [
    ('team_number', '0'), ('team_number', 'abc'), ('team_name', ''), ('auto_tips', '-1'),
    ('auto_tips', '1.5'), ('teleop_tips', 'NaN'), ('auto_rating', '6'), ('auto_rating', '0'),
    ('flower_intake', 'injected option'), ('game_pieces', 'invalid'), ('autonomous_description', ''),
])
def test_scouting_validates_answers_on_server(website, field, value):
    app, _, _ = website
    client = app.test_client()
    login(client)
    tokens = start(client, create_group(client))
    data = answers(tokens)
    data[field] = value
    response = client.post('/scouting/fill', data=data)
    assert response.status_code == 400
    assert response.json['error']
    with app.app_context():
        assert responses() == []


def test_scouting_profiles_summaries_sorting_deletion_and_restart(website):
    app, _, _ = website
    client = app.test_client()
    login(client)
    newer = create_group(client, 'Later competition', '2026-12-20')
    older = create_group(client, 'Earlier competition', '2026-11-01')
    tokens = start(client, newer)
    response = client.post('/scouting/fill', data=answers(tokens))
    assert response.status_code == 200 and 'saved' in response.json['message']
    # A retried submission must not create duplicate observations.
    assert client.post('/scouting/fill', data=answers(tokens)).status_code == 200
    with client.session_transaction() as state:
        tokens['submission'] = state['scouting_submission']
    data = answers(tokens)
    data.update(auto_tips='8', teleop_tips='20', auto_rating='2', flower_intake='No')
    assert client.post('/scouting/fill', data=data).status_code == 200
    login(client)
    tokens = start(client, older)
    assert client.post('/scouting/fill', data=answers(tokens)).status_code == 200
    login(client)
    members = BeautifulSoup(client.get('/team').data, 'html.parser')
    assert members.select_one('a[href="/team/outreach"]')
    assert not members.select_one('form[action="/scouting/groups"]')
    assert not members.select_one('.scout-profile')
    menu = BeautifulSoup(client.get('/team/outreach').data, 'html.parser')
    assert menu.select_one('a[href="/outreach-responses"]')
    assert menu.select_one('a[href="/team/outreach/scouting"]')
    page = client.get('/team/outreach/scouting')
    soup = BeautifulSoup(page.data, 'html.parser')
    assert [g['data-group-id'] for g in soup.select('[data-group-id]')] == [newer, older]
    assert len(soup.select('.scout-profile')) == 1
    assert soup.select_one('#scout-team-37182')
    assert b'&lt;script&gt;' in page.data and b'<script>alert(' not in page.data
    with app.app_context():
        stats = dashboard()
        assert len(stats['team_profiles']) == 1
        assert len(stats['team_profiles'][0]['rows']) == 3
        rows = responses(newer)
        metrics = {v['label']: v for v in summarize(rows)}
        assert metrics[DEFAULT_QUESTIONS[2]['label']]['average'] == 6
        assert metrics[DEFAULT_QUESTIONS[3]['label']]['average'] == 16
        assert metrics[DEFAULT_QUESTIONS[9]['label']]['average'] == 3
        assert metrics[DEFAULT_QUESTIONS[4]['label']]['counts'] == {'No': 1, 'Yes': 1}
        response_id = rows[0]['id']
    restarted = create_app({'TESTING': True, 'DATA_DIR': app.config['DATA_DIR']})
    with restarted.app_context():
        assert len(responses()) == 3
    assert post(client, f'/scouting/responses/{response_id}/delete').status_code == 302
    assert post(client, f'/scouting/groups/{newer}/delete').status_code == 302
    with app.app_context():
        assert len(responses()) == 1
        assert get_db().execute('SELECT COUNT(*) FROM scouting_handoffs WHERE group_id=?', (newer,)).fetchone()[0] == 0
        assert get_db().execute('PRAGMA foreign_key_check').fetchall() == []
    assert post(client, f'/scouting/groups/{older}/delete').status_code == 302
    with app.app_context():
        assert dashboard()['team_profiles'] == []


def test_scouting_form_edits_preserve_snapshots_and_handle_conflicts(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    ident = create_group(editor)
    tokens = start(editor, ident)
    assert editor.post('/scouting/fill', data=answers(tokens)).status_code == 200
    visitor = editor
    editor = app.test_client()
    login(editor, 'second@example.com')
    questions = copy.deepcopy(DEFAULT_QUESTIONS)
    # Remove a question, change a type, add a choice question and a comment.
    questions = [q for q in questions if q['id'] != 'teleop_tips']
    questions[2].update(type='textarea', label='Autonomous tips and notes')
    questions.extend([
        dict(id='drive', label='Drive type', type='checkbox', required=True, options=['Mecanum', 'Tank']),
        dict(id='extra_notes', label='Scouter notes', type='textarea', help='Include comments.', required=False),
    ])
    fields = dict(title='Edited competition', event_date='2026-12-20', instructions='Thanks for scouting!',
                  questions=json.dumps(questions), revision='1')
    assert post(editor, f'/scouting/groups/{ident}/edit', fields).status_code == 302
    assert post(editor, f'/scouting/groups/{ident}/edit', fields).status_code == 409
    with visitor.session_transaction() as state:
        tokens['submission'] = state['scouting_submission']
    assert visitor.post('/scouting/fill', data=answers(tokens)).status_code == 409
    tokens['revision'] = '2'
    data = answers(tokens)
    data['auto_tips'] = 'Four tips with two starting positions'
    assert visitor.post('/scouting/fill', data=data).status_code == 400
    data['drive'] = ['Mecanum', 'Tank']
    assert visitor.post('/scouting/fill', data=data).status_code == 200
    with app.app_context():
        rows = responses(ident)
        assert len(rows) == 2
        assert rows[0]['answers']['drive'] == ['Mecanum', 'Tank']
        assert 'teleop_tips' not in rows[0]['answers']
        assert rows[1]['answers']['teleop_tips'] == 12
        assert rows[1]['questions'][2]['type'] == 'number'
        assert rows[0]['questions'][2]['type'] == 'textarea'
        metric = next(m for m in summarize(rows) if m['label'] == DEFAULT_QUESTIONS[2]['label'])
        assert metric['average'] == 4
    fields['revision'] = '2'
    for bad_questions in [questions[1:], questions + [questions[0]], [dict(q, type='html') for q in questions],
                          questions + [dict(id='submission', label='Reserved ID', type='text')]]:
        fields['questions'] = json.dumps(bad_questions)
        assert post(editor, f'/scouting/groups/{ident}/edit', fields).status_code == 400


def test_scouting_expiry_and_deleted_group_invalidate_handoffs(website):
    app, _, _ = website
    client = app.test_client()
    login(client)
    ident = create_group(client)
    tokens = start(client, ident)
    with app.app_context():
        get_db().execute('UPDATE scouting_handoffs SET expires_at=?', (int(time.time()) - 1,))
    assert client.get('/scouting/fill').status_code == 403
    assert client.post('/scouting/fill', data=answers(tokens)).status_code == 403
    login(client)
    tokens = start(client, ident)
    manager = app.test_client()
    login(manager, 'second@example.com')
    assert post(manager, f'/scouting/groups/{ident}/delete').status_code == 302
    assert client.get('/scouting/fill').status_code == 403
    assert client.post('/scouting/fill', data=answers(tokens)).status_code == 403
