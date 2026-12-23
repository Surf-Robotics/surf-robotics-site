"""Package verified Electron runtimes without needing a browser installation.

Mac ZIP entries (including symlinks) are preserved without extracting on Windows.
The stock runtime's Mach-O signatures remain intact; the changed main executable
gets an ad-hoc signature bound to Surf Chat's Info.plist and sealed resources.
Developer ID signing/notarization and execution checks still require a Mac.
"""
import argparse
import copy
import hashlib
import io
import json
from pathlib import Path
import plistlib
import shutil
import stat
import subprocess
import zipfile

from PIL import Image, ImageOps
from scripts.download_runtime import runtime

DESKTOP = Path(__file__).resolve().parent
VERSION = '2.0.0'
TARGETS = {
    'windows': ('win32', 'x64', 'Surf Chat Windows.zip'),
    'mac': ('darwin', 'arm64', 'Surf Chat Mac.zip'),
    'mac-intel': ('darwin', 'x64', 'Surf Chat Mac Intel.zip'),
}


def zip_bytes(bundle, name, data, mode=0o644):
    entry = zipfile.ZipInfo(name)
    entry.create_system = 3
    entry.external_attr = (stat.S_IFREG | mode) << 16
    entry.compress_type = zipfile.ZIP_DEFLATED
    bundle.writestr(entry, data)


def icon_bytes():
    image = Image.open(DESKTOP.parent / 'surf_chat/static/brand/surf-logo.png').convert('RGBA')
    canvas = Image.new('RGBA', (1024,1024))
    fitted = ImageOps.contain(image, canvas.size, Image.Resampling.LANCZOS)
    canvas.alpha_composite(fitted, ((1024-fitted.width)//2, (1024-fitted.height)//2))
    buffer = io.BytesIO()
    canvas.save(buffer, format='ICNS')
    return buffer.getvalue()


def build(target, rcodesign=None):
    platform, arch, filename = TARGETS[target]
    app_asar = DESKTOP / 'build/app.asar'
    if not app_asar.is_file():
        raise ValueError('Run npm run pack:asar in desktop/ before packaging.')
    output = DESKTOP / 'dist' / ('macos' if platform == 'darwin' else '') / filename
    output.parent.mkdir(parents=True, exist_ok=True)
    staging = DESKTOP / 'build' / ('sign-' + target)
    staging.mkdir(parents=True, exist_ok=True)
    manifest = {'version':VERSION, 'electron':json.loads((DESKTOP/'package.json').read_text())['devDependencies']['electron'],
                'platform':platform, 'arch':arch, 'self_contained':True}
    with zipfile.ZipFile(runtime(platform, arch)) as source, zipfile.ZipFile(output, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as package:
        replacements = {}
        if platform == 'darwin':
            if not rcodesign:
                raise ValueError('Set --rcodesign to the rcodesign executable for Mac packaging.')
            plist = plistlib.loads(source.read('Electron.app/Contents/Info.plist'))
            plist.update(CFBundleName='Surf Chat', CFBundleDisplayName='Surf Chat',
                         CFBundleIdentifier='org.surfbots.surfchat', CFBundleVersion=VERSION,
                         CFBundleShortVersionString=VERSION)
            replacements['Electron.app/Contents/Info.plist'] = plistlib.dumps(plist)
            replacements['Electron.app/Contents/Resources/electron.icns'] = icon_bytes()
        files, files2 = {}, {}
        for entry in source.infolist():
            if entry.filename.endswith('/'):
                continue
            old = entry.filename
            if platform == 'darwin' and old == 'Electron.app/Contents/MacOS/Electron':
                (staging/'Electron').write_bytes(source.read(entry))
                continue
            new = old.replace('Electron.app/', 'Surf Chat.app/', 1) if platform == 'darwin' else old
            if platform == 'win32' and old == 'electron.exe':
                new = 'Surf Chat.exe'
            output_entry = copy.copy(entry)
            output_entry.filename = new
            output_entry.compress_type = zipfile.ZIP_DEFLATED
            sha1, sha256 = hashlib.sha1(), hashlib.sha256()
            if old in replacements:
                data = replacements[old]
                package.writestr(output_entry, data)
                sha1.update(data); sha256.update(data)
            else:
                with source.open(entry) as incoming, package.open(output_entry, 'w') as outgoing:
                    while chunk := incoming.read(1024*1024):
                        outgoing.write(chunk); sha1.update(chunk); sha256.update(chunk)
            if platform == 'darwin' and old.startswith('Electron.app/Contents/'):
                relative = old.removeprefix('Electron.app/Contents/')
                if relative == 'Info.plist':
                    continue
                if stat.S_ISLNK(entry.external_attr >> 16):
                    files2[relative] = {'symlink':source.read(entry).decode()}
                else:
                    files[relative] = sha1.digest()
                    files2[relative] = {'hash':sha1.digest(), 'hash2':sha256.digest()}
        asar = app_asar.read_bytes()
        if platform == 'darwin':
            zip_bytes(package, 'Surf Chat.app/Contents/Resources/app.asar', asar)
            files['Resources/app.asar'] = hashlib.sha1(asar).digest()
            files2['Resources/app.asar'] = {'hash':hashlib.sha1(asar).digest(), 'hash2':hashlib.sha256(asar).digest()}
            code_resources = plistlib.dumps({'files':files, 'files2':files2,
                'rules':{'^.*':True, '^Info\\.plist$':{'omit':True}, '^MacOS/':{'omit':True}},
                'rules2':{'^.*':True, '^Info\\.plist$':{'omit':True}, '^MacOS/':{'omit':True}}})
            (staging/'CodeResources').write_bytes(code_resources)
            (staging/'Info.plist').write_bytes(replacements['Electron.app/Contents/Info.plist'])
            subprocess.run([str(Path(rcodesign).resolve()), 'sign', '--timestamp-url', 'none',
                '--binary-identifier', 'org.surfbots.surfchat', '--info-plist-file', 'Info.plist',
                '--code-resources-file', 'CodeResources', 'Electron'], cwd=staging, check=True)
            zip_bytes(package, 'Surf Chat.app/Contents/MacOS/Electron', (staging/'Electron').read_bytes(), 0o755)
            zip_bytes(package, 'Surf Chat.app/Contents/_CodeSignature/CodeResources', code_resources)
        else:
            zip_bytes(package, 'resources/app.asar', asar)
            zip_bytes(package, 'Install.ps1', (DESKTOP/'Install.ps1').read_bytes())
        zip_bytes(package, 'SurfChat-release.json', json.dumps(manifest, indent=2).encode())
        zip_bytes(package, 'README.txt', (DESKTOP/'README.md').read_bytes())
    print(f'Built {output} ({output.stat().st_size / 1024**2:.1f} MB)', flush=True)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--target', choices=[*TARGETS, 'all'], default='all')
    parser.add_argument('--rcodesign', default=shutil.which('rcodesign'))
    args = parser.parse_args()
    for target in TARGETS if args.target == 'all' else [args.target]:
        build(target, args.rcodesign)
