"""Public desktop releases with an explicit confirmation before downloading."""
from pathlib import Path

from flask import Blueprint, abort, render_template, request, send_file

bp = Blueprint('downloads', __name__)
RELEASE_DIR = Path(__file__).resolve().parent / 'releases'
RELEASES = {
    'windows': {'platform':'Windows', 'filename':'Surf Chat Windows.zip',
                'requires':'Windows 10 or 11 with Microsoft Edge installed.',
                'install':'Extract the ZIP, then open Surf Chat.exe. The included Install.ps1 optionally adds a Start menu shortcut.'},
    'mac': {'platform':'Mac', 'filename':'Surf Chat Mac.zip',
            'requires':'A Mac with Microsoft Edge or Google Chrome installed in Applications.',
            'install':'Extract the ZIP in Finder, drag Surf Chat.app into Applications, then open it.'},
}


def release_info(platform):
    if platform not in RELEASES:
        abort(404)
    release = dict(RELEASES[platform], key=platform)
    path = RELEASE_DIR / release['filename']
    release['available'] = path.is_file()
    release['size'] = f'{path.stat().st_size / (1024 * 1024):.1f} MB' if release['available'] else None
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
        response = send_file(RELEASE_DIR / release['filename'], as_attachment=True,
                             download_name=release['filename'], mimetype='application/zip', max_age=0)
        response.headers['Cache-Control'] = 'private, no-store'
        return response
    return render_template('surf-chat-confirm.html', release=release)
