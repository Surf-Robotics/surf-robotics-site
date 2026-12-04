"""Create a portable macOS .app/ZIP, including executable permissions, on any OS."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import plistlib
import shlex
import stat
import zipfile

from PIL import Image, ImageOps

try:
    from .surf_chat import DEFAULT_SITE, site_origin
except ImportError:
    from surf_chat import DEFAULT_SITE, site_origin

DESKTOP = Path(__file__).resolve().parent


def build(output: Path, site: str = DEFAULT_SITE) -> Path:
    origin = site_origin(site)
    output = Path(output)
    contents = output / 'Surf Chat.app' / 'Contents'
    executable = contents / 'MacOS' / 'SurfChat'
    resources = contents / 'Resources'
    executable.parent.mkdir(parents=True, exist_ok=True)
    resources.mkdir(parents=True, exist_ok=True)

    script = (DESKTOP / 'macos' / 'launch.sh').read_text(encoding='utf-8')
    script = script.replace('__SURF_CHAT_URL__', shlex.quote(origin + '/chat/?desktop=1'))
    script = script.replace('__PROFILE_ID__', hashlib.sha256(origin.encode()).hexdigest()[:16])
    executable.write_bytes(script.encode('utf-8'))  # LF endings are required by macOS.
    executable.chmod(0o755)
    metadata = {
        'CFBundleName':'Surf Chat', 'CFBundleDisplayName':'Surf Chat',
        'CFBundleIdentifier':'org.surfbots.surfchat', 'CFBundleExecutable':'SurfChat',
        'CFBundlePackageType':'APPL', 'CFBundleInfoDictionaryVersion':'6.0',
        'CFBundleShortVersionString':'1.0.0', 'CFBundleVersion':'1',
        'CFBundleIconFile':'SurfChat.icns', 'NSHighResolutionCapable':True,
    }
    (contents / 'Info.plist').write_bytes(plistlib.dumps(metadata))
    (contents / 'PkgInfo').write_bytes(b'APPL????')
    image = Image.open(DESKTOP.parent / 'surf_chat' / 'static' / 'brand' / 'surf-logo.png').convert('RGBA')
    icon = Image.new('RGBA', (1024, 1024))
    fitted = ImageOps.contain(image, (1024, 1024), Image.Resampling.LANCZOS)
    icon.alpha_composite(fitted, ((1024-fitted.width)//2, (1024-fitted.height)//2))
    icon.save(resources / 'SurfChat.icns', format='ICNS')
    readme = output / 'README Mac.txt'
    readme.write_text((DESKTOP / 'macos' / 'README.txt').read_text(encoding='utf-8').replace(DEFAULT_SITE, origin), encoding='utf-8')
    archive = output / 'Surf Chat Mac.zip'
    # Explicit UNIX modes keep the launcher executable when built on Windows.
    with zipfile.ZipFile(archive, 'w', compression=zipfile.ZIP_DEFLATED) as bundle:
        for path in sorted((output / 'Surf Chat.app').rglob('*')) + [readme]:
            if path.is_file():
                entry = zipfile.ZipInfo(path.relative_to(output).as_posix())
                entry.create_system = 3
                mode = 0o755 if path == executable else 0o644
                entry.external_attr = (stat.S_IFREG | mode) << 16
                entry.compress_type = zipfile.ZIP_DEFLATED
                bundle.writestr(entry, path.read_bytes())
    return archive


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Package Surf Chat for macOS')
    parser.add_argument('--output', type=Path, default=DESKTOP / 'dist' / 'macos')
    parser.add_argument('--site', default=DEFAULT_SITE)
    args = parser.parse_args()
    print(build(args.output, args.site))
