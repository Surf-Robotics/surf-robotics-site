"""Exercise visible download links, confirmation, and the shipped release bytes."""
import hashlib
import io
import zipfile

from bs4 import BeautifulSoup
from fastapi.testclient import TestClient
import pytest

from app import downloads
from surf_chat import attach_chat
from test_flask_site import website


@pytest.mark.parametrize('platform', ['windows', 'mac', 'mac-intel'])
def test_release_requires_confirmation_and_downloads_packaged_zip(website, platform):
    site, _, _ = website
    client = TestClient(attach_chat(site), base_url='https://www.surfbots.org')
    homepage = BeautifulSoup(client.get('/').text, 'html.parser')
    assert not homepage.select_one('a[href="/surf-chat"]')
    landing = BeautifulSoup(client.get('/surf-chat').text, 'html.parser')
    url = '/surf-chat/download/' + platform
    assert landing.select_one(f'a[href="{url}"]')
    confirmation = client.get(url)
    assert confirmation.status_code == 200
    assert confirmation.headers['content-type'].startswith('text/html')
    assert 'content-disposition' not in confirmation.headers
    soup = BeautifulSoup(confirmation.text, 'html.parser')
    form = soup.select_one(f'form[action="{url}"][method="post"]')
    assert form and 'Confirm download' in form.get_text()
    token = form.select_one('input[name="csrf_token"]')['value']
    assert client.post(url).status_code == 400
    response = client.post(url, data={'csrf_token':token})
    assert response.status_code == 200 and response.headers['content-type'] == 'application/zip'
    assert response.headers['content-disposition'].startswith('attachment;')
    metadata = downloads.release_info(platform)
    assert hashlib.sha256(response.content).hexdigest() == metadata['sha256']
    assert int(response.headers['Content-Length']) == len(response.content)
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        assert archive.testzip() is None
        assert ('Surf Chat.exe' if platform == 'windows' else 'Surf Chat.app/Contents/Info.plist') in archive.namelist()
        runtime = 'resources/app.asar' if platform == 'windows' else 'Surf Chat.app/Contents/Resources/app.asar'
        assert runtime in archive.namelist()


def test_missing_or_unknown_download_has_no_broken_download_button(website, tmp_path, monkeypatch):
    site, _, _ = website
    client = site.test_client()
    monkeypatch.setattr(downloads, 'RELEASE_DIR', tmp_path)
    assert client.get('/surf-chat/download/linux').status_code == 404
    page = client.get('/surf-chat/download/mac')
    soup = BeautifulSoup(page.data, 'html.parser')
    assert not soup.select('form')
    assert 'currently unavailable' in soup.get_text()
    token = soup.select_one('meta[name="csrf-token"]')['content']
    assert client.post('/surf-chat/download/mac', data={'csrf_token':token}).status_code == 404
    assert client.post('/surf-chat/download/mac', data={'csrf_token':token}, headers={'Origin':'https://unrelated.example'}).status_code == 403


def test_public_pages_do_not_link_to_surf_chat(website):
    site, _, _ = website
    client = site.test_client()
    for path in ('/', '/about', '/season', '/robot', '/blog', '/outreach', '/sponsors',
                 '/live-media', '/resources', '/team', '/workshops/register', '/workshops/complete'):
        page = BeautifulSoup(client.get(path).data, 'html.parser')
        assert not page.select('a[href^="/surf-chat"], a[href^="/chat/"]'), path
