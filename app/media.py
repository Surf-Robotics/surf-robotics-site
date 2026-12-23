"""Managed local media. The data directory is never a static directory."""
import hashlib
import os
import uuid
from pathlib import Path
from flask import Blueprint, abort, current_app, g, request, send_file
from PIL import Image, UnidentifiedImageError
from .db import get_db
from .image_optimization import optimized_photo

bp = Blueprint('media', __name__)
ALLOWED_UPLOAD_TYPES = {'image/jpeg': '.jpg', 'image/png': '.png', 'image/gif': '.gif', 'image/webp': '.webp', 'video/mp4': '.mp4', 'video/webm': '.webm', 'video/quicktime': '.mov', 'application/pdf': '.pdf'}


def valid_media(value):
    url = str(value.get('url', ''))
    if url in {'/static/robots/surf-v3-8.jpg', '/static/robots/surf-v3-5.jpg'}:
        return value.get('type') == 'image/jpeg'
    if url.startswith('/media/'):
        return bool(get_db().execute('SELECT 1 FROM assets WHERE id=?', (url.split('/')[-1],)).fetchone())
    return bool(get_db().execute('SELECT 1 FROM asset_aliases WHERE url=?', (url,)).fetchone())


def inspect_file(path, claimed):
    if claimed.startswith('image/'):
        try:
            with Image.open(path) as image:
                mime = Image.MIME.get(image.format)
                image.verify()
            if mime not in ALLOWED_UPLOAD_TYPES:
                raise ValueError('Choose a JPEG, PNG, GIF, or WebP image.')
            return mime
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
            raise ValueError('This file is not a supported image.') from exc
    with open(path, 'rb') as source:
        head = source.read(32)
    if claimed in ('video/mp4', 'video/quicktime') and head[4:8] == b'ftyp':
        return claimed
    if claimed == 'video/webm' and head[:4] == b'\x1aE\xdf\xa3':
        return claimed
    if claimed == 'application/pdf' and head.startswith(b'%PDF-'):
        return claimed
    raise ValueError('Choose a supported image, MP4/MOV/WebM video, or PDF document.')


def save_upload(file):
    claimed = file.mimetype
    if claimed not in ALLOWED_UPLOAD_TYPES:
        raise ValueError('Unsupported upload type.')
    base = Path(current_app.config['DATA_DIR'])
    ident = uuid.uuid4().hex
    temporary = base / 'assets' / (ident + '.part')
    temporary.parent.mkdir(parents=True, exist_ok=True)
    try:
        size = 0
        checksum = hashlib.sha256()
        with temporary.open('wb') as target:
            while chunk := file.stream.read(1024 * 1024):
                size += len(chunk)
                g.total_media_bytes = g.get('total_media_bytes', 0) + len(chunk)
                if g.total_media_bytes > current_app.config['MAX_MEDIA_BYTES']:
                    raise ValueError('Uploads must total 100 MB or less per request.')
                target.write(chunk)
                checksum.update(chunk)
        mime = inspect_file(temporary, claimed)
        category = 'images' if mime.startswith('image/') else 'videos' if mime.startswith('video/') else 'documents'
        relative = f'assets/{category}/{ident}{ALLOWED_UPLOAD_TYPES[mime]}'
        destination = base / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        os.replace(temporary, destination)
        g.setdefault('new_assets', []).append(destination)
        name = Path(file.filename.replace('\\', '/')).name[:255]
        checksum = checksum.hexdigest()
        get_db().execute('INSERT INTO assets(id,path,name,mime,size,checksum) VALUES(?,?,?,?,?,?)', (ident, relative, name, mime, size, checksum))
        if mime.startswith('image/'):
            display = optimized_photo(destination, base, {'id': ident, 'mime': mime, 'checksum': checksum})
            if display != destination:
                g.new_assets.append(display)
        return {'url': '/media/' + ident, 'name': name, 'type': mime, 'id': ident}
    finally:
        temporary.unlink(missing_ok=True)


def serve_asset(row):
    if not row:
        abort(404)
    public = row['legacy_public'] or get_db().execute('SELECT 1 FROM asset_links WHERE asset_id=? AND public=1', (row['id'],)).fetchone()
    if not public and not g.get('user'):
        abort(404)
    directory = Path(current_app.config['DATA_DIR']).resolve()
    path = (directory / row['path']).resolve()
    if directory not in path.parents or not path.is_file():
        abort(404)
    if row['mime'].startswith('image/') and request.args.get('original') != '1':
        path = optimized_photo(path, directory, row)
    response = send_file(path, mimetype=row['mime'], conditional=True, download_name=row['name'], as_attachment=row['mime']=='application/pdf')
    response.headers['Cache-Control'] = 'public, max-age=3600' if public else 'private, no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    return response


@bp.get('/media/<ident>')
def media(ident):
    return serve_asset(get_db().execute('SELECT * FROM assets WHERE id=?', (ident,)).fetchone())
