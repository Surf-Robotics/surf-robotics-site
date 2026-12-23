"""Shared public competition and robot data."""
from datetime import date, datetime, time
from zoneinfo import ZoneInfo
import re

from . import store
from .media import valid_media

PACIFIC = ZoneInfo('America/Los_Angeles')
DEFAULT_EVENT = dict(name='NorCal FTC League Meet 3', day='2027-01-16',
                     start='', state='scheduled', video='', replay='')


def event_fields(form):
    event = {field: form.get('event_' + field, '').strip() for field in DEFAULT_EVENT}
    if not 1 <= len(event['name']) <= 120 or event['state'] not in ('scheduled', 'live', 'ended'):
        raise ValueError('Enter an event name and select a broadcast status.')
    try:
        date.fromisoformat(event['day'])
        if event['start']:
            datetime.strptime(event['start'], '%H:%M')
    except ValueError:
        raise ValueError('Enter a date and, if known, a Pacific start time.') from None
    for field in ('video', 'replay'):
        if event[field] and not re.fullmatch(r'[A-Za-z0-9_-]{11}', event[field]):
            raise ValueError('Enter an 11-character YouTube video ID or leave it blank.')
    return event


def broadcast():
    event = store.setting('broadcast', DEFAULT_EVENT).copy()
    day = date.fromisoformat(event['day'])
    start = time.fromisoformat(event['start']) if event['start'] else time()
    moment = datetime.combine(day, start, PACIFIC)
    event['timestamp'] = moment.isoformat()
    event['date_label'] = day.strftime('%B %d, %Y').replace(' 0', ' ')
    if datetime.now(PACIFIC).date() > day:
        event['state'] = 'ended'
    return event


def newest_first(robots):
    def version(robot):
        # Ranges like V3.6-v3.8 are filed under their starting version.
        match = re.search(r'\bv(\d+(?:\.\d+)*)', robot['title'], re.I)
        return tuple(map(int, match[1].split('.'))) if match else ()

    return sorted(robots, key=version, reverse=True)


def photos(robots):
    gallery = []
    seen = set()
    for robot in robots:
        for media in robot.get('media') or []:
            if not isinstance(media, dict) or not str(media.get('type', '')).startswith('image/'):
                continue
            url = media.get('url')
            if url and url not in seen and valid_media(media):
                gallery.append(dict(url=url, title=robot['title'], caption=media.get('caption', '')))
                seen.add(url)
    return gallery


def outreach_hours():
    for stat in store.page('home', False).get('stats', []):
        if str(stat.get('label', '')).strip().lower() == 'outreach hours':
            return stat.get('value') or 'Not reported'
    return 'Not reported'
