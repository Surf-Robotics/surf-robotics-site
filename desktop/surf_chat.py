"""Surf Chat for Windows: a dedicated, persistent Edge app window."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.parse import urlsplit

DEFAULT_SITE = 'https://www.surfbots.org'


def site_origin(value: str) -> str:
    parsed = urlsplit(value)
    if (parsed.scheme not in ('https', 'http') or not parsed.hostname or parsed.username or parsed.password
            or parsed.path not in ('', '/') or parsed.query or parsed.fragment):
        raise ValueError('The site must be an HTTPS origin, for example https://www.surfbots.org.')
    if parsed.scheme == 'http' and parsed.hostname not in ('localhost', '127.0.0.1', '::1'):
        raise ValueError('HTTP is allowed only for a local development server.')
    return value.rstrip('/')


def find_edge() -> Path:
    import winreg
    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe') as key:
                candidate = Path(winreg.QueryValue(key, None).strip('"'))
                if candidate.is_file():
                    return candidate
        except OSError:
            pass
    for variable in ('PROGRAMFILES(X86)', 'PROGRAMFILES', 'LOCALAPPDATA'):
        directory = os.environ.get(variable)
        if directory:
            candidate = Path(directory) / 'Microsoft/Edge/Application/msedge.exe'
            if candidate.is_file():
                return candidate
    raise RuntimeError('Surf Chat requires Microsoft Edge. Install Edge, then open Surf Chat again.')


def launch_command(site: str) -> list[str]:
    origin = site_origin(site)
    identity = hashlib.sha256(origin.encode()).hexdigest()[:16]
    profile = Path(os.environ['LOCALAPPDATA']) / 'Surf Chat' / 'Profiles' / identity
    return [str(find_edge()), '--app=' + origin + '/chat/?desktop=1',
            '--user-data-dir=' + str(profile), '--no-first-run', '--no-default-browser-check',
            '--window-size=1280,850']


def main() -> int:
    parser = argparse.ArgumentParser(description='Surf Chat desktop app')
    parser.add_argument('--site', default=os.environ.get('SURF_CHAT_SITE', DEFAULT_SITE),
                        help='Website origin (HTTPS, or HTTP on localhost for development)')
    parser.add_argument('--print-command', action='store_true', help='Print the launch configuration without opening a window')
    args = parser.parse_args()
    try:
        command = launch_command(args.site)
        if args.print_command:
            print(json.dumps(command, indent=2))
        else:
            subprocess.Popen(command, close_fds=True)
        return 0
    except (OSError, ValueError, RuntimeError) as error:
        if args.print_command:
            print(str(error), file=sys.stderr)
        else:
            ctypes.windll.user32.MessageBoxW(None, str(error), 'Surf Chat', 0x10)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
