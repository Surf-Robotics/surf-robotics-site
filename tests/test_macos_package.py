"""Verify Mac artifacts contain native engines, preserved links, and app code."""
import hashlib
import json
from pathlib import Path
import plistlib
import stat
import struct
import zipfile

import pytest

DIST = Path(__file__).resolve().parents[1] / 'desktop/dist/macos'


@pytest.mark.parametrize(('filename','cpu','arch'), [('Surf Chat Mac.zip',0x0100000c,'arm64'), ('Surf Chat Mac Intel.zip',0x01000007,'x64')])
def test_mac_package_contains_bundled_engine_and_matching_signature_resources(filename, cpu, arch):
    with zipfile.ZipFile(DIST/filename) as package:
        metadata = plistlib.loads(package.read('Surf Chat.app/Contents/Info.plist'))
        assert metadata['CFBundleDisplayName'] == 'Surf Chat'
        assert metadata['CFBundleIdentifier'] == 'org.surfbots.surfchat'
        assert metadata['CFBundleShortVersionString'] == '2.0.0'
        executable = 'Surf Chat.app/Contents/MacOS/' + metadata['CFBundleExecutable']
        entry = package.getinfo(executable)
        assert stat.S_IMODE(entry.external_attr>>16) == 0o755
        binary = package.read(executable)
        assert binary[:4] == b'\xcf\xfa\xed\xfe'  # 64-bit native Mach-O, not a shell launcher.
        assert struct.unpack('<I', binary[4:8])[0] == cpu
        assert any(stat.S_ISLNK(item.external_attr>>16) for item in package.infolist())
        asar = package.read('Surf Chat.app/Contents/Resources/app.asar')
        assert b'surf:google' in asar and b'nodeIntegration: false' in asar
        assert b'Microsoft Edge.app' not in asar and b'--app=' not in asar
        resources = plistlib.loads(package.read('Surf Chat.app/Contents/_CodeSignature/CodeResources'))
        assert resources['files2']['Resources/app.asar']['hash2'] == hashlib.sha256(asar).digest()
        release = json.loads(package.read('SurfChat-release.json'))
        assert release['self_contained'] and release['arch'] == arch
