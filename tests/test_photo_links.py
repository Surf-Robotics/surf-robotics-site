from bs4 import BeautifulSoup

from app import store
from app.db import get_db
from test_flask_site import login, png, post, website


def test_existing_and_future_outreach_photos_are_not_links(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    assert post(editor, '/media-library', {'media': (png(), 'outreach.png')},
                content_type='multipart/form-data').status_code == 302
    with app.app_context():
        asset_id = get_db().execute("SELECT id FROM assets WHERE name='outreach.png'").fetchone()[0]
        body = (f'<p><a href="https://example.org/photo">Before <span><img src="/media/{asset_id}" '
                'alt="Outreach photo"></span> after</a></p><p><a href="https://example.org/event">Event details</a></p>')
        # Simulate a section saved before photo links were removed.
        store.save_page('outreach', {'title': 'Outreach', 'intro': '', 'eyebrow': '', 'layout': 'custom',
                                    'blocks': [{'title': 'Little Potato outreach', 'body': body, 'media': []}]})
        store.set_setting('outreach_cms_published', True)

    visitor = app.test_client()
    section = BeautifulSoup(visitor.get('/outreach').data, 'html.parser').select_one('.cms-copy')
    image = section.find('img', alt='Outreach photo')
    assert image and image.find_parent('a') is None
    assert [link.get_text(strip=True) for link in section.select('a[href="https://example.org/photo"]')] == ['Before', 'after']
    assert section.find('a', string='Event details')['href'] == 'https://example.org/event'
    assert visitor.get(image['src']).status_code == 200
    with app.app_context():
        assert 'href="https://example.org/photo"' in store.page('outreach', False)['blocks'][0]['body']

    # Newly saved sections remove the photo link but retain ordinary text links.
    fields = {'title': 'Outreach', 'layout': 'custom', 'block__0__title': 'New photos',
              'block__0__body': body, 'intent': 'publish'}
    assert post(editor, '/pages/outreach/edit', fields).status_code == 302
    section = BeautifulSoup(visitor.get('/outreach').data, 'html.parser').select_one('.cms-copy')
    assert section.find('img', alt='Outreach photo').find_parent('a') is None
    assert [link.get_text(strip=True) for link in section.select('a[href="https://example.org/photo"]')] == ['Before', 'after']
    assert section.find('a', string='Event details')['href'] == 'https://example.org/event'
    with app.app_context():
        saved = BeautifulSoup(store.page('outreach', False)['blocks'][0]['body'], 'html.parser')
        assert saved.find('img').find_parent('a') is None


def test_saved_custom_sections_and_post_uploads_keep_photos_unlinked(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    fields = {'title': 'Little Potato outreach', 'category': 'Outreach', 'excerpt': 'Our visit',
              'date': '2026-12-21', 'intent': 'publish', 'media': (png(), 'visit.png'),
              'link_label': 'Event details', 'link_url': 'https://example.org/event'}
    assert post(editor, '/publish', fields, content_type='multipart/form-data').status_code == 302
    visitor = app.test_client()
    article = BeautifulSoup(visitor.get('/blog').data, 'html.parser').find('h3', string='Little Potato outreach').find_parent('article')
    image = article.find('img', alt='visit.png')
    assert image and image.find_parent('a') is None
    assert visitor.get(image['src']).status_code == 200
    assert article.find('a', string='Event details')['href'] == 'https://example.org/event'

    # Older custom page sections also receive the presentation-only fix.
    body = (f'<a href="https://example.org/photo"><img src="{image["src"]}" alt="Saved photo"></a>'
            '<a href="https://example.org/event">Event details</a>')
    with app.app_context():
        store.set_setting('page_editor:sponsors', {'order': ['cprevious'],
                          'sections': {'cprevious': {'title': 'Saved photos', 'body': body}}})
    page = BeautifulSoup(visitor.get('/sponsors').data, 'html.parser')
    section = page.find('h2', string='Saved photos').find_parent('section')
    assert section.find('img', alt='Saved photo').find_parent('a') is None
    assert section.find('a', string='Event details')['href'] == 'https://example.org/event'


def test_gallery_shows_current_and_new_photos_without_links(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    for name in ('gallery-first.png', 'gallery-later.png'):
        assert post(editor, '/media-library', {'media': (png(), name)},
                    content_type='multipart/form-data').status_code == 302
    with app.app_context():
        robots = store.records('robots')
        for robot, name in zip(robots, ('gallery-first.png', 'gallery-later.png')):
            asset_id = get_db().execute('SELECT id FROM assets WHERE name=?', (name,)).fetchone()[0]
            robot['media'] = [{'name': name, 'type': 'image/png', 'url': '/media/' + asset_id}]
        store.save_records('robots', robots)

    visitor = app.test_client()
    for path in ('/', '/live-media'):
        soup = BeautifulSoup(visitor.get(path).data, 'html.parser')
        photos = soup.select('.gallery-preview .gallery-photo img')
        assert len(photos) >= 2
        assert all(photo.find_parent('a') is None for photo in photos)
        assert all(visitor.get(photo['src']).status_code == 200 for photo in photos)
        if path == '/':
            assert soup.select_one('.gallery-preview figcaption a')['href'] == '/live-media#gallery'
    assert soup.select_one('#gallery-filters')
