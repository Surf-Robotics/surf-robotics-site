"""Copy built desktop ZIPs into the website's deployable release directory."""
from pathlib import Path
import shutil
import zipfile

DESKTOP = Path(__file__).resolve().parent
SOURCES = (DESKTOP / 'dist' / 'Surf Chat Windows.zip', DESKTOP / 'dist' / 'macos' / 'Surf Chat Mac.zip')


def stage(destination=None):
    destination = Path(destination) if destination else DESKTOP.parent / 'app' / 'releases'
    for source in SOURCES:
        if not source.is_file():
            raise FileNotFoundError(f'Build {source.name} before staging website downloads.')
        with zipfile.ZipFile(source) as archive:
            if archive.testzip():
                raise ValueError(f'{source.name} contains a corrupt ZIP entry.')
    destination.mkdir(parents=True, exist_ok=True)
    for source in SOURCES:
        shutil.copyfile(source, destination / source.name)
    return destination


if __name__ == '__main__':
    print(stage())
