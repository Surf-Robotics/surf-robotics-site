"""Activity stream for member-visible website and team changes."""
import re
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from flask import g

from .db import get_db

ACTION_LABELS = {
    'blog_published': 'Published a blog post',
    'blog_updated': 'Updated a blog post',
    'blog_draft_saved': 'Saved a blog draft',
    'blog_draft_updated': 'Updated a blog draft',
    'blog_deleted': 'Deleted a blog post',
    'blog_comment_deleted': 'Deleted a blog comment',
    'blog_comment_replied': 'Replied to a blog comment',
    'blog_comment_reply_edited': 'Edited a blog comment reply',
    'home_updated': 'Updated the home page',
    'about_updated': 'Updated the About Us page',
    'page_published': 'Published a website page',
    'page_draft_saved': 'Saved a website page draft',
    'navigation_updated': 'Updated navigation and footer',
    'outreach_forms_updated': 'Updated outreach forms',
    'media_uploaded': 'Uploaded website media',
    'media_deleted': 'Deleted website media',
    'robot_added': 'Added a robot entry',
    'robot_updated': 'Updated a robot entry',
    'robot_deleted': 'Deleted a robot entry',
    'season_updated': 'Updated season information',
    'season_created': 'Created a season',
    'season_activated': 'Changed the active season',
    'materials_requested': 'Requested materials',
    'materials_updated': 'Updated a materials request',
    'materials_deleted': 'Deleted a materials request',
    'materials_status_updated': 'Updated an order status',
    'materials_bulk_updated': 'Updated several order statuses',
    'outreach_response_deleted': 'Deleted an outreach response',
    'team_todo_added': 'Added a team to-do item',
    'team_todo_completed': 'Completed a team to-do item',
    'team_todo_reopened': 'Reopened a team to-do item',
    'scouting_group_created': 'Created a scouting form group',
    'scouting_form_updated': 'Updated a scouting form',
    'scouting_group_deleted': 'Deleted a scouting form group and results',
    'scouting_response_deleted': 'Deleted a scouting response',
    'scouting_handoff_started': 'Started a scouting handoff and signed out',
}


def record(action, target='', details=''):
    """Record a short, non-sensitive summary for an authenticated member action."""
    user = g.get('user')
    if not user:
        return
    actor = str(user.get('email', '')).strip().lower()
    if not actor:
        return
    get_db().execute(
        'INSERT INTO member_activity(actor,action,target,details) VALUES(?,?,?,?)',
        (actor[:254], str(action)[:80], str(target or '')[:240], str(details or '')[:1400]),
    )


def recent(limit=200):
    rows = get_db().execute(
        'SELECT actor,action,target,details,created_at FROM member_activity ORDER BY datetime(created_at) DESC,id DESC LIMIT ?',
        (max(1, min(int(limit), 500)),),
    )
    events = []
    for row in rows:
        event = dict(row)
        event['label'] = ACTION_LABELS.get(event['action'], event['action'].replace('_', ' ').capitalize())
        try:
            parsed = datetime.fromisoformat(event['created_at'].replace('Z', '+00:00'))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            event['display_time'] = parsed.astimezone(ZoneInfo('America/Los_Angeles')).strftime('%b %d, %Y %I:%M %p %Z')
        except (TypeError, ValueError, OverflowError):
            event['display_time'] = re.sub(
                r'(?:Z|[+-]\d{2}:?\d{2})$', '', str(event['created_at']).replace('T', ' ', 1),
            ).strip()
        events.append(event)
    return events
