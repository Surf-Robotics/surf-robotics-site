"""Validated content editor actions, now dispatched by Flask."""
import json
import secrets
import uuid
import re
from pathlib import Path
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit
from flask import Blueprint, request, redirect, abort, make_response
from . import activity
from .auth import member_required
from .media import save_upload
from .services import _load_posts, _save_posts, _load_robots, _save_robots, _load_home_data, _save_home_data, _save_about_data, _save_season_data
from .rendering import _escape, _display_date, _collect_editor_rows, _paragraphs, _replace_dynamic_region, _safe_page_url, _render_home_page, _render_about_page, _site_editor_field, _site_editor_repeater, _render_home_editor, _render_about_editor, _render_post, _render_blog, _robot_media_html, _render_robot_page, _render_season_page, _render_robot_editor, _render_season_editor, _render_editor, _render_outreach_form, _validate_outreach_response, _render_outreach_responses
bp = Blueprint('edit_actions', __name__)
html_response = lambda page, status=200: make_response(page, status)

@bp.post('/save-home')
@member_required
def save_home():
    form = request.form.to_dict()
    form['remove_media'] = ','.join(request.form.getlist('remove_media'))
    uploads = [{'name': f.filename, 'type': f.mimetype, 'file': f} for f in request.files.getlist('media') if f.filename]
    raw = {key: form.get(key, '').replace('\r\n', '\n').replace('\r', '\n').strip() for key in ('page_title', 'donation_banner_text', 'donation_button_label', 'donation_url', 'donation_dismiss_label', 'hero_eyebrow', 'hero_title', 'hero_subtitle', 'highlights_eyebrow', 'highlights_title', 'season_teaser_description', 'latest_updates_eyebrow', 'kickoff_video_title', 'kickoff_video_id')}
    action_rows = _collect_editor_rows(form, 'action', ('label', 'url', 'style', 'season_link'))
    stat_rows = _collect_editor_rows(form, 'stat', ('value', 'label'))
    highlight_rows = _collect_editor_rows(form, 'highlight', ('title', 'description'))
    allowed_lengths = {'page_title': 160, 'donation_banner_text': 1200, 'donation_button_label': 100, 'donation_url': 2000, 'donation_dismiss_label': 100, 'hero_eyebrow': 160, 'hero_title': 300, 'hero_subtitle': 160, 'highlights_eyebrow': 120, 'highlights_title': 240, 'season_teaser_description': 1000, 'latest_updates_eyebrow': 120, 'kickoff_video_title': 160, 'kickoff_video_id': 11}
    too_long = any((len(raw[key]) > limit for (key, limit) in allowed_lengths.items()))
    donation_url = _safe_page_url(raw['donation_url']) if raw['donation_url'] else ''
    bad_links = bool(raw['donation_url'] and (not donation_url))
    cleaned_actions = []
    for item in action_rows:
        url = _safe_page_url(item.get('url', ''))
        if item.get('url') and (not url) or len(item.get('label', '')) > 100:
            bad_links = True
            break
        if item.get('label') and url:
            cleaned_actions.append({'label': item['label'], 'url': url, 'style': 'ghost' if item.get('style') == 'ghost' else 'primary', 'season_link': item.get('season_link') == '1'})
    if len(action_rows) > 30 or len(stat_rows) > 20 or len(highlight_rows) > 30 or too_long or bad_links or any((len(item.get('value', '')) > 60 or len(item.get('label', '')) > 100 for item in stat_rows)) or any((len(item.get('title', '')) > 100 or len(item.get('description', '')) > 1200 for item in highlight_rows)) or (raw['kickoff_video_id'] and (not re.fullmatch('[A-Za-z0-9_-]{11}', raw['kickoff_video_id']))):
        return html_response(_render_home_editor(error='Check field lengths, use valid HTTPS or site links, and keep the video ID to 11 characters.'), 400)
    current = _load_home_data()
    current_media = current.get('media', []) if isinstance(current.get('media', []), list) else []
    kept_media = [item for (index, item) in enumerate(current_media) if not form.get(f'home_remove_media_{index}') == '1']
    try:
        for upload in uploads:
            saved_media = save_upload(upload['file'])
            kept_media.append({'name': str(upload['name']), 'type': str(upload['type']), 'url': saved_media['url'], 'alt': Path(str(upload['name'])).stem[:160] or 'Surf Robotics media'})
        home_data = {**raw, 'donation_banner_enabled': form.get('donation_banner_enabled') == '1', 'donation_url': donation_url, 'hero_actions': cleaned_actions, 'media': kept_media, 'stats': stat_rows, 'highlights': highlight_rows}
        _save_home_data(home_data)
        activity.record('home_updated', raw['page_title'] or 'Home page')
    except (OSError, ValueError, json.JSONDecodeError) as error:
        return html_response(_render_home_editor(error=f'The home page could not be saved: {_escape(str(error))}'), 500)
    return redirect('/home/edit?status=saved')

@bp.post('/save-about')
@member_required
def save_about():
    form = request.form.to_dict()
    form['remove_media'] = ','.join(request.form.getlist('remove_media'))
    uploads = [{'name': f.filename, 'type': f.mimetype, 'file': f} for f in request.files.getlist('media') if f.filename]
    text_fields = ('page_title', 'hero_eyebrow', 'hero_title', 'story_eyebrow', 'story_title', 'story_text', 'socials_title', 'mission_quote', 'mission_subtitle', 'team_eyebrow', 'team_title', 'mentors_eyebrow', 'mentors_title', 'values_eyebrow', 'values_title')
    raw = {key: form.get(key, '').replace('\r\n', '\n').replace('\r', '\n').strip() for key in text_fields}
    facts = _collect_editor_rows(form, 'fact', ('text',))
    socials = _collect_editor_rows(form, 'social', ('label', 'url'))
    members = _collect_editor_rows(form, 'member', ('initials', 'name', 'role', 'bio', 'hue'))
    mentors = _collect_editor_rows(form, 'mentor', ('initials', 'name', 'role', 'bio', 'hue'))
    values = _collect_editor_rows(form, 'value', ('title', 'description'))
    limits = {'page_title': 160, 'hero_eyebrow': 120, 'hero_title': 120, 'story_eyebrow': 120, 'story_title': 160, 'story_text': 5000, 'socials_title': 120, 'mission_quote': 500, 'mission_subtitle': 500, 'team_eyebrow': 120, 'team_title': 120, 'mentors_eyebrow': 120, 'mentors_title': 120, 'values_eyebrow': 120, 'values_title': 120}
    too_long = any((len(raw[key]) > limit for (key, limit) in limits.items()))
    invalid_social = any((not (url := _safe_page_url(item.get('url', ''))).startswith('https://') for item in socials if item.get('label') or item.get('url')))
    people_invalid = False
    for entries in (members, mentors):
        for item in entries:
            try:
                hue = int(item.get('hue', '195') or '195')
            except ValueError:
                hue = -1
            if hue < 0 or hue > 359 or any((len(item.get(key, '')) > limit for (key, limit) in (('initials', 8), ('name', 120), ('role', 160), ('bio', 3000)))):
                people_invalid = True
                break
            item['hue'] = str(hue)
    if too_long or invalid_social or people_invalid or (len(facts) > 40) or (len(socials) > 20) or (len(members) > 30) or (len(mentors) > 20) or (len(values) > 30) or any((len(item.get('text', '')) > 100 for item in facts)) or any((len(item.get('label', '')) > 100 or len(item.get('url', '')) > 2000 for item in socials)) or any((len(item.get('title', '')) > 120 or len(item.get('description', '')) > 1200 for item in values)):
        return html_response(_render_about_editor(error='Check field lengths, use HTTPS for social links, and enter avatar hues from 0 to 359.'), 400)
    saved_data = {**raw, 'story_facts': facts, 'socials': socials, 'team_members': members, 'mentors': mentors, 'values': values}
    try:
        _save_about_data(saved_data)
        activity.record('about_updated', raw['page_title'] or 'About Us')
    except (OSError, ValueError, json.JSONDecodeError) as error:
        return html_response(_render_about_editor(error=f'The About page could not be saved: {_escape(str(error))}'), 500)
    return redirect('/about/edit?status=saved')

@bp.post('/save-robot')
@member_required
def save_robot():
    form = request.form.to_dict()
    form['remove_media'] = ','.join(request.form.getlist('remove_media'))
    uploads = [{'name': f.filename, 'type': f.mimetype, 'file': f} for f in request.files.getlist('media') if f.filename]
    robot_id = form.get('id', '').strip()
    title = form.get('title', '').strip()
    description = form.get('description', '').replace('\r\n', '\n').replace('\r', '\n').strip()
    media_caption = form.get('media_caption', '').strip()
    if not title or not description:
        return html_response(_render_robot_editor(selected_id=robot_id, error='Add a robot name and description before saving.'), 400)
    if len(title) > 120 or len(description) > 10000 or len(media_caption) > 300:
        return html_response(_render_robot_editor(selected_id=robot_id, error='One or more fields are longer than the allowed limit.'), 400)
    try:
        robots = _load_robots()
        existing = next((robot for robot in robots if robot.get('id') == robot_id), None) if robot_id else None
        if robot_id and existing is None:
            return abort(404, 'Robot entry not found')
        media = list(existing.get('media', [])) if existing and isinstance(existing.get('media'), list) else []
        remove_media = {value for (key, value) in form.items() if key.startswith('remove_media_')}
        media = [item for item in media if not isinstance(item, dict) or item.get('url') not in remove_media]
        for upload in uploads:
            saved_media = save_upload(upload['file'])
            media.append({'name': str(upload['name']), 'type': str(upload['type']), 'url': saved_media['url'], 'caption': media_caption})
        saved_robot = {'id': robot_id or uuid.uuid4().hex, 'title': title, 'description': description, 'media': media}
        if existing:
            robots[robots.index(existing)] = saved_robot
        else:
            robots.insert(0, saved_robot)
        _save_robots(robots)
        activity.record('robot_updated' if existing else 'robot_added', title)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        return html_response(_render_robot_editor(selected_id=robot_id, error=f'The robot entry could not be saved: {_escape(str(error))}'), 500)
    return redirect('/robot/edit?status=' + ('updated' if robot_id else 'added'))

@bp.post('/delete-robot')
@member_required
def delete_robot():
    form = request.form.to_dict()
    form['remove_media'] = ','.join(request.form.getlist('remove_media'))
    uploads = [{'name': f.filename, 'type': f.mimetype, 'file': f} for f in request.files.getlist('media') if f.filename]
    robot_id = form.get('id', '').strip()
    robots = _load_robots()
    remaining = [robot for robot in robots if robot.get('id') != robot_id]
    if not robot_id or len(remaining) == len(robots):
        return abort(404, 'Robot entry not found')
    deleted_robot = next(robot for robot in robots if robot.get('id') == robot_id)
    _save_robots(remaining)
    activity.record('robot_deleted', deleted_robot.get('title', 'Robot entry'))
    return redirect('/robot/edit?status=deleted')

@bp.post('/save-season')
@member_required
def save_season():
    form = request.form.to_dict()
    form['remove_media'] = ','.join(request.form.getlist('remove_media'))
    uploads = [{'name': f.filename, 'type': f.mimetype, 'file': f} for f in request.files.getlist('media') if f.filename]
    short = form.get('season_short', '').strip()
    full = form.get('season_full', '').strip()
    hero_title = form.get('hero_title', '').strip()
    hero_subtitle = form.get('hero_subtitle', '').strip()
    game_name = form.get('game_name', '').strip()
    game_description = form.get('game_description', '').replace('\r\n', '\n').replace('\r', '\n').strip()
    design_title = form.get('design_title', '').strip()
    design_intro = form.get('design_intro', '').replace('\r\n', '\n').replace('\r', '\n').strip()
    process_entries = _collect_editor_rows(form, 'process', ('title', 'date', 'description'))
    competition_records = _collect_editor_rows(form, 'competition', ('event', 'date', 'result', 'record', 'awards'))
    competition_note = form.get('competition_note', '').replace('\r\n', '\n').replace('\r', '\n').strip()
    notebook_title = form.get('notebook_title', '').strip()
    notebook_description = form.get('notebook_description', '').replace('\r\n', '\n').replace('\r', '\n').strip()
    notebook_url = form.get('notebook_url', '').strip()
    notebook_label = form.get('notebook_label', '').strip()
    too_long = len(short) > 24 or len(full) > 24 or len(hero_title) > 120 or (len(hero_subtitle) > 300) or (len(game_name) > 120) or (len(game_description) > 5000) or (len(design_title) > 120) or (len(design_intro) > 5000) or (len(competition_note) > 3000) or (len(notebook_title) > 120) or (len(notebook_description) > 5000) or (len(notebook_url) > 2000) or (len(notebook_label) > 120) or any((len(entry.get('title', '')) > 120 or len(entry.get('date', '')) > 100 or len(entry.get('description', '')) > 5000 for entry in process_entries)) or any((len(entry.get('event', '')) > 160 or len(entry.get('date', '')) > 100 or len(entry.get('result', '')) > 180 or (len(entry.get('record', '')) > 100) or (len(entry.get('awards', '')) > 1200) for entry in competition_records))
    try:
        parsed_notebook_url = urlsplit(notebook_url)
        invalid_notebook_url = bool(notebook_url) and (parsed_notebook_url.scheme != 'https' or not parsed_notebook_url.netloc)
    except ValueError:
        invalid_notebook_url = True
    if not short or not full or (not hero_title):
        return html_response(_render_season_editor(error='Enter the season labels and page heading.'), 400)
    if len(process_entries) > 100 or len(competition_records) > 100:
        return html_response(_render_season_editor(error='Use no more than 100 process updates and 100 competition entries.'), 400)
    if too_long or invalid_notebook_url:
        return html_response(_render_season_editor(error='Check the field lengths and use an HTTPS notebook link.'), 400)
    season_data = {'season_short': short, 'season_full': full, 'hero_title': hero_title, 'hero_subtitle': hero_subtitle, 'game_name': game_name, 'game_description': game_description, 'design_title': design_title or 'Design Process', 'design_intro': design_intro, 'process_entries': process_entries, 'competition_records': competition_records, 'competition_note': competition_note, 'notebook_title': notebook_title or 'Engineering Notebook', 'notebook_description': notebook_description, 'notebook_url': notebook_url, 'notebook_label': notebook_label or 'Open notebook'}
    try:
        _save_season_data(season_data)
        activity.record('season_updated', full)
    except OSError as error:
        return html_response(_render_season_editor(error=f'The season page could not be saved: {_escape(str(error))}'), 500)
    return redirect('/season/edit?status=saved&season_id=' + form.get('season_id', ''))

@bp.post('/delete-post')
@member_required
def delete_post():
    form = request.form.to_dict()
    form['remove_media'] = ','.join(request.form.getlist('remove_media'))
    uploads = [{'name': f.filename, 'type': f.mimetype, 'file': f} for f in request.files.getlist('media') if f.filename]
    post_id = form.get('id', '')
    posts = _load_posts()
    deleted_post = next((post for post in posts if post.get('id') == post_id), None)
    remaining = [post for post in posts if post.get('id') != post_id]
    if not post_id or len(remaining) == len(posts):
        return abort(404, 'Post not found')
    _save_posts(remaining)
    activity.record('blog_deleted', (deleted_post or {}).get('title', 'Blog post'))
    return redirect('/blog/edit?status=deleted')

@bp.post('/publish')
@member_required
def publish():
    form = request.form.to_dict()
    form['remove_media'] = ','.join(request.form.getlist('remove_media'))
    uploads = [{'name': f.filename, 'type': f.mimetype, 'file': f} for f in request.files.getlist('media') if f.filename]
    post_id = form.get('id', '').strip()
    title = form.get('title', '').strip()
    category = form.get('category', '').strip()
    excerpt = form.get('excerpt', '').strip()
    body = form.get('body', '').replace('\r\n', '\n').replace('\r', '\n').strip()
    link_label = form.get('link_label', '').strip()
    link_url = form.get('link_url', '').strip()
    link_label_2 = form.get('link_label_2', '').strip()
    link_url_2 = form.get('link_url_2', '').strip()
    theme = form.get('theme', 'card-sand')
    raw_date = form.get('date', '').strip() or datetime.now(ZoneInfo('America/Los_Angeles')).date().isoformat()
    if not title or not category or (not excerpt):
        return html_response(_render_editor(selected_id=post_id, error='Add a title, topic, and summary before publishing.'), 400)
    if len(title) > 120 or len(category) > 40 or len(excerpt) > 1200 or (len(body) > 12000):
        return html_response(_render_editor(selected_id=post_id, error='One or more fields are longer than the allowed limit.'), 400)
    if any(len(label) > 120 for label in (link_label, link_label_2)) or any(len(url) > 2000 or (url and not url.startswith('https://')) for url in (link_url, link_url_2)):
        return html_response(_render_editor(selected_id=post_id, error='Use an HTTPS link and a label under 120 characters.'), 400)
    try:
        parsed_date = date.fromisoformat(raw_date).isoformat()
    except ValueError:
        return html_response(_render_editor(selected_id=post_id, error='Choose a valid post date.'), 400)
    if theme not in {'card-sand', 'card-teal'}:
        theme = 'card-sand'
    media = []
    links = [{'label': label or url, 'url': url} for label, url in ((link_label, link_url), (link_label_2, link_url_2)) if url]
    new_post = {'id': post_id or uuid.uuid4().hex, 'status': 'draft' if form.get('intent') == 'draft' else 'published', 'title': title, 'category': category, 'theme': theme, 'date': parsed_date, 'excerpt': excerpt, 'body': body, 'media': media, 'links': links}
    try:
        posts = _load_posts()
        existing = next((post for post in posts if post.get('id') == post_id), None) if post_id else None
        if post_id and existing is None:
            return abort(404, 'Post not found')
        if existing:
            removed = set(form.get('remove_media', '').split(','))
            new_post['media'] = [item for item in existing.get('media', []) if item.get('url') not in removed]
        for upload in uploads:
            saved_media = save_upload(upload['file'])
            new_post['media'].append({'name': str(upload['name']), 'type': str(upload['type']), 'url': saved_media['url']})
        if existing:
            posts[posts.index(existing)] = new_post
        else:
            posts.insert(0, new_post)
        _save_posts(posts)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        return html_response(_render_editor(selected_id=post_id, error=f'The post could not be saved: {error}'), 500)
    was_published = bool(existing and existing.get('status') == 'published')
    if new_post['status'] == 'draft':
        action = 'blog_draft_updated' if existing else 'blog_draft_saved'
    else:
        action = 'blog_updated' if was_published else 'blog_published'
    activity.record(action, title)
    return redirect('/blog/edit?status=' + ('updated' if post_id else 'published'))
