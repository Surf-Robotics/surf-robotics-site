# Local Surf Robotics website

The application now uses Flask and SQLite. See [README.md](README.md) for setup,
member editors, migration, backup/restore, and Coolify deployment instructions.

Run `run_localhost.bat`, or `.\.venv\Scripts\python localhost.py`, then open
http://127.0.0.1:8000. The live data is in `data/`. Archived pages, media, and
JSON files are in `legacy/`, with the old private JSON files under
`legacy/.private/`. These are migration sources rather than live website data.

Member chat is at http://127.0.0.1:8000/chat/. Sign in through the website's
member page first; chat shares that session. `run_localhost.bat` installs any
missing chat dependencies and starts both apps through Uvicorn. Restart an
already running local server after installing this integration.

On the VPS, use `/opt/surfbots` as the physical data directory. The Coolify
container mounts it at `/app/data`.
