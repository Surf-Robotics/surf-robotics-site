"""Private scouting groups, versioned answers, and submission-only device handoffs."""
import hashlib
import json
import re
import secrets
import time
import uuid
from collections import Counter
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from flask import Blueprint, abort, g, jsonify, redirect, render_template, request, session

from . import activity, auth, store
from .db import get_db

bp = Blueprint('scouting', __name__)
TYPES = ('text', 'textarea', 'number', 'radio', 'checkbox', 'select', 'rating', 'section')
IDENTITY = ('team_number', 'team_name')
RESERVED_IDS = {'csrf_token', 'revision', 'submission', 'action', 'reset', 'elements', 'submit', 'method'}
DEFAULT_QUESTIONS = [
    dict(id='team_number', label='FTC team number', type='text', required=True,
         help='Use the official numeric team number.'),
    dict(id='team_name', label='Team name', type='text', required=True),
    dict(id='auto_tips', label='How many tips can your robot get in autonomous?', type='number', required=True),
    dict(id='teleop_tips', label='How many tips can your robot get in teleop?', type='number', required=True),
    dict(id='flower_intake', label='Can your robot intake from flowers?', type='radio', required=True,
         options=['Yes', 'No', 'Not sure']),
    dict(id='used_cad', label='Did you use CAD to model your robot?', type='radio', required=True,
         options=['Yes', 'No', 'Not sure']),
    dict(id='game_pieces', label='What can your robot intake and shoot?', type='select', required=True,
         options=['Pollen', 'Nectar', 'Both', 'Neither', 'Not sure']),
    dict(id='autonomous_section', label='Autonomous', type='section',
         help='Describe your routine, scoring, consistency, and starting positions.'),
    dict(id='autonomous_description', label='Describe your autonomous routine', type='textarea', required=True),
    dict(id='auto_rating', label='Rate your autonomous', type='rating', required=True,
         help='1 = needs work; 5 = excellent and consistent.'),
    dict(id='comments', label='Additional comments', type='textarea', required=False),
]


def now():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')


def group_or_404(ident):
    row = get_db().execute('SELECT * FROM scouting_groups WHERE id=?', (ident,)).fetchone()
    if not row:
        abort(404)
    group = dict(row)
    group['questions'] = json.loads(group['questions'])
    return group


def responses(group_id=None):
    sql = 'SELECT * FROM scouting_responses'
    args = ()
    if group_id:
        sql += ' WHERE group_id=?'
        args = (group_id,)
    rows = []
    for row in get_db().execute(sql + ' ORDER BY submitted_at DESC,id DESC', args):
        item = dict(row)
        item['questions'] = json.loads(item['questions'])
        item['answers'] = json.loads(item['answers'])
        local_time = datetime.fromisoformat(item['submitted_at']).astimezone(ZoneInfo('America/Los_Angeles'))
        item['display_time'] = local_time.strftime('%b %d, %Y %I:%M %p %Z')
        item['display_date'] = local_time.strftime('%Y-%m-%d')
        rows.append(item)
    return rows


def summarize(rows):
    """Use saved question types so edits never reinterpret historical answers."""
    metrics = {}
    for row in rows:
        for q in row['questions']:
            value = row['answers'].get(q['id'])
            if q['type'] not in ('number', 'rating', 'radio', 'select', 'checkbox') or value in (None, '', []):
                continue
            key = (q['id'], q['type'])
            metric = metrics.setdefault(key, dict(label=q['label'], type=q['type'], values=[]))
            metric['values'].extend(value if isinstance(value, list) else [value])
    result = []
    for metric in metrics.values():
        values = metric.pop('values')
        if metric['type'] in ('number', 'rating'):
            metric.update(average=round(sum(values) / len(values), 2), minimum=min(values),
                          maximum=max(values), count=len(values))
        else:
            metric['counts'] = dict(Counter(values))
        result.append(metric)
    return result


def dashboard():
    rows = responses()
    groups = [dict(row) for row in get_db().execute(
        'SELECT g.*, (SELECT COUNT(*) FROM scouting_responses r WHERE r.group_id=g.id) AS response_count '
        'FROM scouting_groups g ORDER BY event_date DESC,created_at DESC,id DESC')]
    teams = {}
    for row in rows:
        team = teams.setdefault(row['team_number'], dict(number=row['team_number'], name=row['team_name'], rows=[]))
        team['rows'].append(row)
    profiles = sorted(teams.values(), key=lambda team: int(team['number']))
    for team in profiles:
        team['metrics'] = summarize(team['rows'])
    return dict(groups=groups, scouting_rows=rows, team_profiles=profiles,
                scouting_metrics=summarize(rows))


def validate_questions(raw):
    if not isinstance(raw, list) or not 2 <= len(raw) <= 60:
        raise ValueError('Use between 2 and 60 questions, including team number and name.')
    result, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError('Invalid question.')
        ident, kind = item.get('id', ''), item.get('type')
        label, help_text = item.get('label', ''), item.get('help', '')
        if (not isinstance(ident, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', ident)
                or ident in seen or ident in RESERVED_IDS):
            raise ValueError('Questions must have unique valid IDs.')
        if kind not in TYPES or not isinstance(label, str) or not 1 <= len(label.strip()) <= 300:
            raise ValueError('Each question needs a label up to 300 characters and a supported type.')
        if not isinstance(help_text, str) or len(help_text) > 2000:
            raise ValueError('Question comments must be at most 2,000 characters.')
        q = dict(id=ident, type=kind, label=label.strip(), help=help_text.strip(), required=bool(item.get('required')))
        if ident in IDENTITY and (kind != 'text' or not q['required']):
            raise ValueError('Team number and name must remain required text questions for team profiles.')
        if kind in ('radio', 'select', 'checkbox'):
            options = item.get('options')
            if (not isinstance(options, list) or not 1 <= len(options) <= 30
                    or any(not isinstance(v, str) or not v.strip() or len(v) > 200 for v in options)):
                raise ValueError('Choice questions need 1 to 30 options, each up to 200 characters.')
            q['options'] = list(dict.fromkeys(v.strip() for v in options))
        seen.add(ident)
        result.append(q)
    if not set(IDENTITY) <= seen:
        raise ValueError('Keep team number and team name so responses can be grouped into profiles.')
    return result


@bp.get('/team/outreach/scouting')
@auth.member_required
def scouting_page():
    return render_template('scouting-page.html', **dashboard())


@bp.post('/scouting/groups')
@auth.member_required
def create_group():
    title = request.form.get('title', '').strip()
    event_date = request.form.get('event_date', '')
    if not 1 <= len(title) <= 160:
        raise ValueError('Enter a group name up to 160 characters.')
    event_date = date.fromisoformat(event_date).isoformat()
    ident = uuid.uuid4().hex
    get_db().execute('INSERT INTO scouting_groups(id,title,event_date,questions,created_at) VALUES(?,?,?,?,?)',
                     (ident, title, event_date, store.encode(DEFAULT_QUESTIONS), now()))
    activity.record('scouting_group_created', title)
    return redirect('/scouting/groups/' + ident + '/edit')


@bp.route('/scouting/groups/<ident>/edit', methods=['GET', 'POST'])
@auth.member_required
def edit_group(ident):
    group = group_or_404(ident)
    if request.method == 'GET':
        return render_template('scouting-editor.html', group=group, question_types=TYPES)
    title = request.form.get('title', '').strip()
    event_date = request.form.get('event_date', '')
    instructions = request.form.get('instructions', '').strip()
    if not 1 <= len(title) <= 160 or len(instructions) > 4000:
        raise ValueError('Use a group name up to 160 characters and instructions up to 4,000 characters.')
    event_date = date.fromisoformat(event_date).isoformat()
    try:
        questions = validate_questions(json.loads(request.form.get('questions', '')))
    except (json.JSONDecodeError, TypeError):
        raise ValueError('The question data is invalid. Reload the editor and try again.')
    if request.form.get('revision') != str(group['revision']):
        abort(409, 'This form was edited elsewhere. Reload before saving.')
    get_db().execute('UPDATE scouting_groups SET title=?,event_date=?,instructions=?,questions=?,revision=revision+1 WHERE id=?',
                     (title, event_date, instructions, store.encode(questions), ident))
    activity.record('scouting_form_updated', title)
    return redirect('/team/outreach/scouting#scouting')


@bp.get('/scouting/groups/<ident>')
@auth.member_required
def group_results(ident):
    group = group_or_404(ident)
    rows = responses(ident)
    return render_template('scouting-results.html', group=group, rows=rows, metrics=summarize(rows))


@bp.post('/scouting/groups/<ident>/delete')
@auth.member_required
def delete_group(ident):
    group = group_or_404(ident)
    get_db().execute('DELETE FROM scouting_groups WHERE id=?', (ident,))
    activity.record('scouting_group_deleted', group['title'])
    return redirect('/team/outreach/scouting#scouting-results')


@bp.post('/scouting/responses/<ident>/delete')
@auth.member_required
def delete_response(ident):
    row = get_db().execute('SELECT group_id,team_number FROM scouting_responses WHERE id=?', (ident,)).fetchone()
    if not row:
        abort(404)
    get_db().execute('DELETE FROM scouting_responses WHERE id=?', (ident,))
    activity.record('scouting_response_deleted', 'Team ' + row['team_number'])
    return redirect('/scouting/groups/' + row['group_id'])


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


@bp.post('/scouting/groups/<ident>/handoff')
@auth.member_required
def start_handoff(ident):
    group_or_404(ident)
    token = secrets.token_urlsafe(32)
    get_db().execute('DELETE FROM scouting_handoffs WHERE expires_at<=?', (int(time.time()),))
    get_db().execute('INSERT INTO scouting_handoffs VALUES(?,?,?)', (token_hash(token), ident, int(time.time()) + 8 * 3600))
    activity.record('scouting_handoff_started', 'Scouting device signed out')
    # Revocation prevents a pre-handoff signed cookie from restoring membership.
    # Other devices belonging to this member must sign in again as well.
    get_db().execute('UPDATE users SET session_version=CAST(session_version AS INTEGER)+1 WHERE id=?', (g.user['id'],))
    session.clear()
    session['scouting_handoff'] = token
    session['scouting_submission'] = uuid.uuid4().hex
    g.user, g.admin, g.member_full_access = None, False, False
    return redirect('/scouting/fill', code=303)


def handoff_group():
    token = session.get('scouting_handoff', '')
    grant = get_db().execute('SELECT group_id FROM scouting_handoffs WHERE token_hash=? AND expires_at>?',
                             (token_hash(token), int(time.time()))).fetchone()
    if not grant:
        abort(403, 'This scouting session has ended. Ask a SURF member to sign in and start a new handoff.')
    return group_or_404(grant['group_id'])


@bp.get('/scouting/fill')
def fill():
    group = handoff_group()
    return render_template('scouting-fill.html', group=group, hide_navigation=True,
                           submission=session['scouting_submission'])


def validate_answers(questions, form):
    answers = {}
    for q in questions:
        ident, kind = q['id'], q['type']
        if kind == 'section':
            continue
        values = [v.strip() for v in form.getlist(ident) if v.strip()]
        if not values:
            if q.get('required'):
                raise ValueError('Please answer: ' + q['label'])
            answers[ident] = [] if kind == 'checkbox' else ''
            continue
        if kind != 'checkbox' and len(values) != 1:
            raise ValueError('Choose one answer for: ' + q['label'])
        value = values[0]
        if any(len(v) > (4000 if kind == 'textarea' else 300) for v in values):
            raise ValueError('Your answer is too long: ' + q['label'])
        if kind in ('radio', 'select', 'checkbox'):
            if any(v not in q['options'] for v in values):
                raise ValueError('Choose a listed option for: ' + q['label'])
            value = list(dict.fromkeys(values)) if kind == 'checkbox' else value
        elif kind in ('number', 'rating'):
            if not re.fullmatch(r'\d{1,6}', value):
                raise ValueError('Enter a nonnegative whole number for: ' + q['label'])
            value = int(value)
            if kind == 'rating' and not 1 <= value <= 5:
                raise ValueError('Choose a rating between 1 and 5.')
        answers[ident] = value
    if not re.fullmatch(r'[0-9]{1,6}', answers['team_number']) or int(answers['team_number']) < 1:
        raise ValueError('Enter a valid numeric FTC team number (1 to 6 digits).')
    answers['team_number'] = str(int(answers['team_number']))
    return answers


@bp.post('/scouting/fill')
def submit():
    group = handoff_group()
    if request.content_length and request.content_length > 256000:
        abort(413)
    nonce = request.form.get('submission', '')
    if nonce not in (session.get('scouting_submission'), session.get('scouting_last_submission')):
        return jsonify(error='This form expired. Reload and try again.'), 409
    existing = get_db().execute('SELECT id FROM scouting_responses WHERE id=? AND group_id=?', (nonce, group['id'])).fetchone()
    if not existing:
        if request.form.get('revision') != str(group['revision']):
            return jsonify(error='The form changed. Reload to use the latest questions.'), 409
        try:
            answers = validate_answers(group['questions'], request.form)
        except ValueError as error:
            return jsonify(error=str(error)), 400
        get_db().execute('INSERT INTO scouting_responses VALUES(?,?,?,?,?,?,?)',
                         (nonce, group['id'], answers['team_number'], answers['team_name'], now(),
                          store.encode(group['questions']), store.encode(answers)))
    session['scouting_last_submission'] = nonce
    session['scouting_submission'] = uuid.uuid4().hex
    return jsonify(message='Thank you! Your scouting response has been saved.', submission=session['scouting_submission'])


@bp.post('/scouting/handoff/end')
def end_handoff():
    token = session.pop('scouting_handoff', '')
    get_db().execute('DELETE FROM scouting_handoffs WHERE token_hash=?', (token_hash(token),))
    session.pop('scouting_submission', None)
    session.pop('scouting_last_submission', None)
    return jsonify(url='/team')


@bp.after_request
def private_scouting(response):
    response.headers['Cache-Control'] = 'private, no-store'
    response.headers['Content-Security-Policy'] = "frame-ancestors 'none'"
    return response
