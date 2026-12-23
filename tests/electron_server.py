"""Temporary synthetic-data service for the real Electron integration check.

Test-only approval simulates a successful Google browser confirmation. This
helper is excluded from deployment and never runs against the live database.
"""
import argparse
import os
from pathlib import Path
import sqlite3
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from starlette.responses import JSONResponse, HTMLResponse
from starlette.routing import Route
import uvicorn

from test_flask_site import website
from surf_chat import attach_chat

parser = argparse.ArgumentParser()
parser.add_argument('--data', type=Path, required=True)
parser.add_argument('--port', type=int, required=True)
args = parser.parse_args()
args.data.mkdir(parents=True, exist_ok=True)
site, _, _ = website.__wrapped__(args.data)
site.config['GOOGLE_CLIENT_ID'] = 'synthetic-test-client'
os.environ['CHAT_SITE_ORIGIN'] = f'http://127.0.0.1:{args.port}'
application = attach_chat(site)


async def approve(request):
    payload = await request.json()
    with sqlite3.connect(site.config['DATABASE']) as db:
        member = db.execute('SELECT id,session_version FROM users WHERE email=?', ('second@example.com',)).fetchone()
        db.execute('UPDATE desktop_signins SET member_id=?,member_version=?,approved_at=? WHERE id=?',
                   (member[0], str(member[1]), int(time.time()), payload['id']))
    return JSONResponse({'ok':True})


application.router.routes.insert(0, Route('/__test/approve', approve, methods=['POST']))
application.router.routes.insert(0, Route('/__test/link', lambda request: HTMLResponse('<h1>Test link inside Surf Chat</h1>')))
uvicorn.run(application, host='127.0.0.1', port=args.port, log_level='warning')
