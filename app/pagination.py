"""Small helpers shared by the incrementally loaded lists."""
import re


def page_offset(args):
    try:
        return max(0, min(int(args.get('offset', 0)), 1_000_000))
    except (TypeError, ValueError):
        return 0


def normalize_text(value):
    return re.sub(r'\s+', ' ', str(value or '')).strip().casefold()
