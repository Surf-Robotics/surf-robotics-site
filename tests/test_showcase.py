from bs4 import BeautifulSoup
import pytest

from app import store, showcase
from test_flask_site import website, login, post


def test_showcase_uses_published_data(website):
    app, _, _ = website
    with app.app_context():
        home = store.page('home')
        home['stats'] = [dict(label='Robots', value='2'), dict(label='Outreach Hours', value='10+')]
        store.save_page('home', home)
        season = store.season()
        season['competition_records'] = [dict(event='League Meet', result='2nd Place')]
        store.save_season(season)
        store.save_season(dict(competition_records=[dict(event='Draft', result='Hidden')]), draft=True)
        count = len(store.records('robots'))
    client = app.test_client()
    page = BeautifulSoup(client.get('/').data, 'html.parser')
    assert '2nd Place' in page.select_one('#results').text
    assert 'Hidden' not in page.select_one('#results').text
    assert page.select_one('.stat-num').text == str(count)
    assert b'10+' in client.get('/outreach').data
    robots = BeautifulSoup(client.get('/robot').data, 'html.parser')
    assert [link.text for link in robots.select('.version-rail a')] == [
        f'SURF V{i}' for i in reversed(range(count))
    ]
    assert page.select_one('.robot-lead').text == robots.select_one('.robot-Change').parent.text.removeprefix('Change: ')
    assert robots.select_one('.robot-version header span').text == 'Latest build'
    for link in robots.select('.version-rail a'):
        version = robots.select_one(link['href'])
        assert version.h2.text in link.text
        assert [label.text for label in version.select('p > strong')] == ['Problem:', 'Change:', 'Result:']
        assert '→' in version.text
    for path in ('/resources', '/static/model.js', '/static/showcase.js', '/static/showcase.css'):
        assert client.get(path).status_code == 200


def test_broadcast_status_and_viewer_access(website):
    app, _, _ = website
    viewer = app.test_client()
    editor = app.test_client()
    login(editor)
    fields = dict(nav__0__label='Members Only', nav__0__url='/team', nav__0__visible='1',
                  event_name='Test Meet', event_day='2099-07-01', event_start='09:00',
                  event_state='scheduled', event_video='abcdef12345', event_replay='ghijkl12345')
    assert post(editor, '/site-editor/settings', fields).status_code == 302
    assert b'2099-07-01T09:00:00-07:00' in viewer.get('/').data
    assert b'abcdef12345' not in viewer.get('/live-media').data
    fields['event_state'] = 'live'
    assert post(editor, '/site-editor/settings', fields).status_code == 302
    assert b'Live now' in viewer.get('/live-media').data
    with viewer.session_transaction() as state:
        state['viewer_until'] = 9999999999
    assert b'abcdef12345' in viewer.get('/live-media').data
    assert b'ghijkl12345' not in viewer.get('/live-media').data
    fields['event_state'] = 'ended'
    assert post(editor, '/site-editor/settings', fields).status_code == 302
    ended = viewer.get('/live-media').data
    assert b'ghijkl12345' in ended and b'abcdef12345' not in ended
    with pytest.raises(ValueError):
        showcase.event_fields(dict(fields, event_video='https://other.example'))


def test_robot_history_and_v5_cover(website):
    app, _, _ = website
    titles = ['SURF V6', 'SURF V5', 'SURF V4', 'SURF V3.6-v3.8',
              'SURF Unnamed Robot v3-v3.5', 'SURF Unnamed V2', 'SURF Unnamed v1', 'SURF Starter 1']
    with app.app_context():
        robots = [dict(id=str(i), title=title, description=title) for i, title in enumerate(titles)]
        robots[1]['media'] = [dict(type='image/jpeg', url='/missing.jpg'),
                              dict(type='image/png', url='/SURF_Logo.png')]
        home = store.page('home')
        home['media'] = [dict(type='image/webp', url='/FIRSTTech_iconHorz_RGB_reverse.png.webp'),
                         dict(type='image/png', url='/SURF_Logo.png')]
        store.save_page('home', home)
        robots.insert(0, robots.pop(3))
        store.save_records('robots', robots)
    client = app.test_client()
    page = BeautifulSoup(client.get('/robot').data, 'html.parser')
    assert [heading.text for heading in page.select('.robot-version h2')] == titles
    assert [link.text for link in page.select('.version-rail a')] == titles
    home = BeautifulSoup(client.get('/').data, 'html.parser')
    assert home.select_one('.robot-lead').text == 'SURF V6'
    assert home.select_one('.hero-photo img')['src'] == '/SURF_Logo.png'
    assert home.select_one('.hero-photo img')['alt'] == 'SURF V5 robot'
    assert not home.select('.home-media img')


def test_robot_photos_migration(website):
    from app.db import get_db
    from test_flask_site import ROOT

    app, _, _ = website
    with app.app_context():
        store.save_records('robots', [
            dict(id='38', title='SURF V3.6-v3.8'),
            dict(id='35', title='SURF Unnamed Robot v3-v3.5', media=[]),
        ])
        sql = (ROOT / 'migrations/020_robot_photos.sql').read_text()
        get_db().executescript(sql)
        get_db().executescript(sql)
    client = app.test_client()
    page = BeautifulSoup(client.get('/robot').data, 'html.parser')
    images = page.select('.robot-version img')
    assert [img['src'] for img in images] == [
        '/static/robots/surf-v3-8.jpg', '/static/robots/surf-v3-5.jpg']
    for img in images:
        response = client.get(img['src'])
        assert response.status_code == 200 and response.mimetype == 'image/jpeg'
