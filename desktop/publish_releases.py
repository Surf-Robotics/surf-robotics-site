"""Copy built desktop ZIPs into the website's deployable release directory."""
from pathlib import Path
import hashlib
import json
import zipfile

DESKTOP = Path(__file__).resolve().parent
SOURCES = {'windows':DESKTOP / 'dist/Surf Chat Windows.zip',
           'mac':DESKTOP / 'dist/macos/Surf Chat Mac.zip',
           'mac-intel':DESKTOP / 'dist/macos/Surf Chat Mac Intel.zip'}
PART_SIZE = 48 * 1024 * 1024


def stage(destination=None):
    destination = Path(destination) if destination else DESKTOP.parent / 'app' / 'releases'
    for key, source in SOURCES.items():
        if not source.is_file():
            raise FileNotFoundError(f'Build {source.name} before staging website downloads.')
        with zipfile.ZipFile(source) as archive:
            metadata = json.loads(archive.read('SurfChat-release.json'))
            if metadata.get('version') != '2.0.0' or not metadata.get('self_contained'):
                raise ValueError(f'{source.name} must be a self-contained version 2 release.')
            expected = ('win32','x64') if key == 'windows' else ('darwin','arm64' if key == 'mac' else 'x64')
            if (metadata.get('platform'), metadata.get('arch')) != expected:
                raise ValueError(f'{source.name} has the wrong architecture.')
            if archive.testzip():
                raise ValueError(f'{source.name} contains a corrupt ZIP entry.')
    destination.mkdir(parents=True, exist_ok=True)
    version = destination / '2.0.0'
    version.mkdir(exist_ok=True)
    manifest = {'version':'2.0.0', 'self_contained':True, 'releases':{}}
    for key, source in SOURCES.items():
        digest = hashlib.sha256()
        parts = []
        with source.open('rb') as incoming:
            while chunk := incoming.read(PART_SIZE):
                name = f'{key}.zip.{len(parts)+1:03}'
                (version / name).write_bytes(chunk)
                digest.update(chunk)
                parts.append(f'2.0.0/{name}')
        manifest['releases'][key] = {'filename':source.name, 'parts':parts, 'size':source.stat().st_size, 'sha256':digest.hexdigest()}
    temporary = destination / 'manifest.json.tmp'
    temporary.write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    temporary.replace(destination / 'manifest.json')
    # Retire the earlier browser-dependent releases, which must not remain served.
    for source in SOURCES.values():
        (destination / source.name).unlink(missing_ok=True)
    return destination


if __name__ == '__main__':
    print(stage())
