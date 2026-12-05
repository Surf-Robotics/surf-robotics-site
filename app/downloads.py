"""Public desktop releases with an explicit confirmation before downloading."""
from pathlib import Path
import json

from flask import Blueprint, Response, abort, render_template, request
from werkzeug.http import dump_options_header

bp = Blueprint('downloads', __name__)
RELEASE_DIR = Path(__file__).resolve().parent / 'releases'
RELEASES = {
    'windows': {'platform':'Windows', 'filename':'Surf Chat Windows.zip',
                'requires':'Windows 10 or 11 (64-bit). No browser installation is needed.',
                'install':'Extract the entire ZIP to a folder, then run Install.ps1 to add Surf Chat to Windows Search and your desktop. Keep all included files together.'},
    'mac': {'platform':'Mac (Apple Silicon)', 'filename':'Surf Chat Mac.zip',
            'requires':'macOS 13 or later on an Apple Silicon Mac. No browser installation is needed.',
            'install':'Extract the ZIP in Finder, drag Surf Chat.app into Applications, then open it.'},
    'mac-intel': {'platform':'Mac (Intel)', 'filename':'Surf Chat Mac Intel.zip',
            'requires':'macOS 13 or later on an Intel Mac. No browser installation is needed.',
            'install':'Extract the ZIP in Finder, drag Surf Chat.app into Applications, then open it.'},
}


def release_info(platform):
    if platform not in RELEASES:
        abort(404)
    release = dict(RELEASES[platform], key=platform)
    release.update(available=False, size=None)
    try:
        manifest = json.loads((RELEASE_DIR/'manifest.json').read_text(encoding='utf-8'))
        item = manifest['releases'][platform]
        paths = [(RELEASE_DIR/name).resolve() for name in item['parts']]
        if (manifest.get('version') == '2.0.0' and manifest.get('self_contained') is True and paths
                and item['filename'] == release['filename']
                and all(path.is_relative_to(RELEASE_DIR.resolve()) and path.is_file() for path in paths)
                and sum(path.stat().st_size for path in paths) == item['size']):
            release.update(available=True, paths=paths, bytes=item['size'], sha256=item['sha256'], size=f"{item['size'] / (1024 * 1024):.1f} MB")
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return release


@bp.get('/surf-chat')
def index():
    return render_template('surf-chat-downloads.html', releases=[release_info(key) for key in RELEASES])


@bp.route('/surf-chat/download/<platform>', methods=['GET', 'POST'])
def download(platform):
    release = release_info(platform)
    if request.method == 'POST':
        if not release['available']:
            abort(404, 'This Surf Chat download is currently unavailable.')
        def chunks():
            for path in release['paths']:
                with path.open('rb') as incoming:
                    while chunk := incoming.read(256*1024):
                        yield chunk
        response = Response(chunks(), mimetype='application/zip')
        response.headers['Content-Disposition'] = dump_options_header('attachment', {'filename':release['filename']})
        response.headers['Content-Length'] = str(release['bytes'])
        response.headers['Cache-Control'] = 'private, no-store'
        return response
    return render_template('surf-chat-confirm.html', release=release)
