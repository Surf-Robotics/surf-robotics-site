import hashlib
import io

from PIL import Image, ImageDraw

from app.db import get_db
from app.image_optimization import MAX_PHOTO_BYTES, MAX_PHOTO_SIDE, cached_photo_path
from test_flask_site import login, png, post, website


def noisy_photo(image_format='JPEG', size=(2400, 1600), exif=None):
    image = Image.effect_noise(size, 100).convert('RGB')
    output = io.BytesIO()
    options = {'quality': 95} if image_format in ('JPEG', 'WEBP') else {}
    if exif:
        options['exif'] = exif
    image.save(output, format=image_format, **options)
    return output.getvalue()


def publish_photo(editor, content, name):
    mime = {'jpg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp'}[name.rsplit('.', 1)[-1]]
    fields = {'title': 'A community visit', 'category': 'Outreach', 'excerpt': 'Event photos',
              'date': '2026-12-21', 'intent': 'publish', 'media': (io.BytesIO(content), name, mime)}
    assert post(editor, '/publish', fields, content_type='multipart/form-data').status_code == 302


def asset_for(app, name):
    with app.app_context():
        return dict(get_db().execute('SELECT * FROM assets WHERE name=?', (name,)).fetchone())


def test_new_photo_has_a_small_display_copy_and_original_is_preserved(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    exif = Image.Exif()
    exif[274] = 6  # A portrait photo stored sideways by the camera.
    original = noisy_photo(exif=exif)
    assert len(original) > MAX_PHOTO_BYTES
    publish_photo(editor, original, 'outreach.jpg')
    asset = asset_for(app, 'outreach.jpg')
    cache = cached_photo_path(app.config['DATA_DIR'], asset)
    assert cache.is_file()  # New uploads are prepared before the first visit.
    assert asset['size'] == len(original)
    assert asset['checksum'] == hashlib.sha256(original).hexdigest()
    assert (app.config['DATA_DIR'] / asset['path']).read_bytes() == original

    visitor = app.test_client()
    url = '/media/' + asset['id']
    response = visitor.get(url)
    assert response.status_code == 200 and response.mimetype == 'image/jpeg'
    assert len(response.data) <= MAX_PHOTO_BYTES < len(original)
    with Image.open(io.BytesIO(response.data)) as image:
        assert max(image.size) <= MAX_PHOTO_SIDE
        assert image.height > image.width
    assert visitor.get(url + '?original=1').data == original
    partial = visitor.get(url, headers={'Range': 'bytes=0-7'})
    assert partial.status_code == 206 and partial.data == response.data[:8]
    assert visitor.get(url, headers={'If-None-Match': response.headers['ETag']}).status_code == 304
    assert b'Open original' in editor.get('/media-library').data


def test_existing_aliases_generate_cached_smaller_copies_on_first_view(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    original = noisy_photo('PNG')
    publish_photo(editor, original, 'past-event.png')
    asset = asset_for(app, 'past-event.png')
    cache = cached_photo_path(app.config['DATA_DIR'], asset)
    cache.unlink()  # Simulate an existing photo from before this feature.
    with app.app_context():
        get_db().execute('INSERT INTO asset_aliases(url,asset_id) VALUES(?,?)',
                         ('/past-event.png', asset['id']))
    visitor = app.test_client()
    response = visitor.get('/past-event.png')
    assert response.status_code == 200 and response.mimetype == 'image/png'
    assert len(response.data) <= MAX_PHOTO_BYTES < len(original)
    with Image.open(io.BytesIO(response.data)) as image:
        assert max(image.size) <= MAX_PHOTO_SIDE
    assert cache.is_file() and visitor.get('/past-event.png?original=1').data == original
    assert visitor.get('/media/' + asset['id']).data == response.data


def test_private_photos_stay_private_and_cached_copies_are_deleted(website):
    app, _, _ = website
    editor, visitor = app.test_client(), app.test_client()
    login(editor)
    original = noisy_photo()
    assert post(editor, '/media-library', {'media': (io.BytesIO(original), 'private.jpg')},
                content_type='multipart/form-data').status_code == 302
    asset = asset_for(app, 'private.jpg')
    cache = cached_photo_path(app.config['DATA_DIR'], asset)
    url = '/media/' + asset['id']
    assert cache.is_file()
    assert visitor.get(url).status_code == 404
    assert visitor.get(url + '?original=1').status_code == 404
    assert len(editor.get(url).data) < len(original)
    assert post(editor, '/media-library/delete', {'id': asset['id']}).status_code == 302
    assert not cache.exists()
    assert not (app.config['DATA_DIR'] / asset['path']).exists()


def test_small_images_and_animated_gifs_are_kept_intact(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    small = png().read()
    frames = [Image.new('RGB', (8, 8), colour) for colour in ('red', 'blue')]
    animation = io.BytesIO()
    frames[0].save(animation, format='GIF', save_all=True, append_images=frames[1:], duration=100, loop=0)
    for name, data in [('small.png', small), ('animation.gif', animation.getvalue())]:
        assert post(editor, '/media-library', {'media': (io.BytesIO(data), name)},
                    content_type='multipart/form-data').status_code == 302
        asset = asset_for(app, name)
        assert editor.get('/media/' + asset['id']).data == data
        assert not cached_photo_path(app.config['DATA_DIR'], asset).exists()
    with Image.open(io.BytesIO(editor.get('/media/' + asset['id']).data)) as image:
        assert image.n_frames == 2


def test_resized_png_keeps_transparency(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    image = Image.new('RGBA', (2600, 1300), (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle((900, 300, 1700, 1000), fill=(255, 0, 0, 128))
    output = io.BytesIO()
    image.save(output, format='PNG')
    assert post(editor, '/media-library', {'media': (io.BytesIO(output.getvalue()), 'transparent.png')},
                content_type='multipart/form-data').status_code == 302
    asset = asset_for(app, 'transparent.png')
    response = editor.get('/media/' + asset['id'])
    with Image.open(io.BytesIO(response.data)) as resized:
        assert resized.width <= MAX_PHOTO_SIDE
        assert resized.convert('RGBA').getpixel((0, 0))[3] == 0
        assert resized.convert('RGBA').getpixel((resized.width // 2, resized.height // 2))[3] == 128


def test_large_webp_is_served_in_the_same_format(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    original = noisy_photo('WEBP', (2200, 1000))
    publish_photo(editor, original, 'outreach.webp')
    asset = asset_for(app, 'outreach.webp')
    visitor = app.test_client()
    url = '/media/' + asset['id']
    response = visitor.get(url)
    assert response.mimetype == 'image/webp'
    assert len(response.data) < len(original)
    with Image.open(io.BytesIO(response.data)) as image:
        assert image.format == 'WEBP' and max(image.size) <= MAX_PHOTO_SIDE
    assert visitor.get(url + '?original=1').data == original


def test_failed_upload_removes_prepared_copies(website):
    app, _, _ = website
    editor = app.test_client()
    login(editor)
    response = post(editor, '/media-library', {'media': [(io.BytesIO(noisy_photo()), 'large.jpg'),
                                                          (io.BytesIO(b'invalid'), 'broken.png')]},
                    content_type='multipart/form-data')
    assert response.status_code == 400
    with app.app_context():
        assert not get_db().execute("SELECT 1 FROM assets WHERE name='large.jpg'").fetchone()
    assert not list((app.config['DATA_DIR'] / '.image-cache').glob('*'))
