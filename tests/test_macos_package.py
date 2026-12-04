"""Check the distributable Mac bundle and its launch contract from any build OS."""
import hashlib
import plistlib
import stat
import zipfile

from desktop.build_macos import build


def test_macos_zip_has_valid_bundle_and_executable_unix_launcher(tmp_path):
    archive = build(tmp_path)
    with zipfile.ZipFile(archive) as package:
        assert package.testzip() is None
        metadata = plistlib.loads(package.read('Surf Chat.app/Contents/Info.plist'))
        assert metadata['CFBundleName'] == metadata['CFBundleDisplayName'] == 'Surf Chat'
        assert metadata['CFBundlePackageType'] == 'APPL'
        executable = 'Surf Chat.app/Contents/MacOS/' + metadata['CFBundleExecutable']
        entry = package.getinfo(executable)
        assert entry.create_system == 3
        assert stat.S_IMODE(entry.external_attr >> 16) == 0o755
        script = package.read(executable)
        assert script.startswith(b'#!/bin/sh\n') and b'\r' not in script
        assert b'https://www.surfbots.org/chat/?desktop=1' in script
        assert b'Microsoft Edge.app' in script and b'Google Chrome.app' in script
        assert b'--user-data-dir=$profile' in script
        assert b'__PROFILE_ID__' not in script and b'__SURF_CHAT_URL__' not in script
        assert package.read('Surf Chat.app/Contents/Resources/SurfChat.icns').startswith(b'icns')
        assert 'README Mac.txt' in package.namelist()


def test_macos_custom_origin_has_separate_profile(tmp_path):
    origin = 'http://localhost:8000'
    archive = build(tmp_path, origin)
    with zipfile.ZipFile(archive) as package:
        script = package.read('Surf Chat.app/Contents/MacOS/SurfChat').decode()
    assert origin + '/chat/?desktop=1' in script
    assert hashlib.sha256(origin.encode()).hexdigest()[:16] in script
