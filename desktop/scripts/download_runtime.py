"""Fetch official, checksum-verified Electron release archives."""
import hashlib
import json
from pathlib import Path
import urllib.request

DESKTOP = Path(__file__).resolve().parents[1]


def runtime(platform, arch):
    version = json.loads((DESKTOP / 'package.json').read_text())['devDependencies']['electron']
    filename = f'electron-v{version}-{platform}-{arch}.zip'
    target = DESKTOP / '.cache' / filename
    expected = json.loads((DESKTOP / 'node_modules' / 'electron' / 'checksums.json').read_text())[filename]
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        urllib.request.urlretrieve(f'https://github.com/electron/electron/releases/download/v{version}/{filename}', target)
    with target.open('rb') as handle:
        digest = hashlib.file_digest(handle, 'sha256').hexdigest() if hasattr(hashlib, 'file_digest') else hashlib.sha256(handle.read()).hexdigest()
    if digest != expected:
        raise ValueError(f'Electron checksum mismatch: {filename}')
    return target


if __name__ == '__main__':
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=3) as executor:
        for path in executor.map(lambda target: runtime(*target), [('win32','x64'), ('darwin','arm64'), ('darwin','x64')]):
            print(path, flush=True)
