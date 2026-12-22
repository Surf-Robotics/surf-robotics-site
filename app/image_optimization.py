"""Create disposable, web-sized copies while keeping uploaded originals intact."""
import logging
import os
import re
import tempfile
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError


MAX_PHOTO_BYTES = 2_000_000
MAX_PHOTO_SIDE = 2048
_VERSION = 'v1'
_log = logging.getLogger(__name__)
_FORMATS = {
    'image/jpeg': ('JPEG', '.jpg', {'quality': 82, 'optimize': True, 'progressive': True}),
    'image/png': ('PNG', '.png', {'compress_level': 6}),
    'image/webp': ('WEBP', '.webp', {'quality': 82, 'method': 4}),
    'image/gif': ('GIF', '.gif', {'optimize': True}),
}


def cached_photo_path(directory, asset):
    ident = str(asset['id'])
    checksum = str(asset['checksum'])
    settings = _FORMATS.get(asset['mime'])
    if not settings or not re.fullmatch(r'[a-f0-9]{32}', ident) or not re.fullmatch(r'[a-f0-9]{64}', checksum):
        return None
    return Path(directory) / '.image-cache' / f'{ident}-{checksum[:16]}-{_VERSION}{settings[1]}'


def cached_photos(directory, ident):
    if not re.fullmatch(r'[a-f0-9]{32}', str(ident)):
        return []
    return list((Path(directory) / '.image-cache').glob(str(ident) + '-*'))


def optimized_photo(original, directory, asset):
    """Return a cached display copy or the original if no smaller copy is needed."""
    original = Path(original)
    target = cached_photo_path(directory, asset)
    if target is None:
        return original
    if target.is_file():
        return target

    pending = None
    try:
        with Image.open(original) as source:
            # Animations are not photographs; never flatten their frames.
            if getattr(source, 'is_animated', False):
                return original
            if max(source.size) <= MAX_PHOTO_SIDE and original.stat().st_size <= MAX_PHOTO_BYTES:
                return original
            if source.format == 'JPEG':
                source.draft(None, (MAX_PHOTO_SIDE * 2, MAX_PHOTO_SIDE * 2))
            image = ImageOps.exif_transpose(source)
            image.thumbnail((MAX_PHOTO_SIDE, MAX_PHOTO_SIDE), Image.Resampling.LANCZOS)
            image_format, _, options = _FORMATS[asset['mime']]
            if image_format == 'JPEG' and image.mode not in ('RGB', 'L'):
                image = image.convert('RGB')

            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(prefix=asset['id'] + '-', suffix='.part',
                                             dir=target.parent, delete=False) as temporary:
                pending = Path(temporary.name)
            # Keep colour profiles when reasonably sized; omit bulky camera metadata.
            profile = source.info.get('icc_profile')
            if (profile and len(profile) <= 128_000 and image.mode == source.mode
                    and image_format in ('JPEG', 'PNG', 'WEBP')):
                options = dict(options, icc_profile=profile)
            while True:
                image.save(pending, format=image_format, **options)
                size = pending.stat().st_size
                if size <= MAX_PHOTO_BYTES or max(image.size) <= 1:
                    break
                scale = max(0.25, min(0.9, (MAX_PHOTO_BYTES / size) ** 0.5 * 0.9))
                dimensions = tuple(max(1, int(side * scale)) for side in image.size)
                image = image.resize(dimensions, Image.Resampling.LANCZOS)
        if pending.stat().st_size >= original.stat().st_size:
            return original
        os.replace(pending, target)
        pending = None
        return target
    except (OSError, ValueError, SyntaxError, UnidentifiedImageError, Image.DecompressionBombError) as exc:
        if target.is_file():
            return target  # Another request may have prepared the same copy.
        # An unsupported or damaged legacy image can still be served unchanged.
        _log.warning('Could not optimize photo %s: %s', asset['id'], exc)
        return original
    finally:
        if pending is not None:
            try:
                pending.unlink(missing_ok=True)
            except OSError:
                _log.warning('Could not remove temporary image %s', pending)
