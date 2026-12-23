# Archived website files

This directory holds the original static website and JSON migration sources.
The active Flask application is in `../app/`, and its live database and media
are in `../data/`.

- HTML, CSS, JavaScript, and the old Python scripts are historical copies.
- Root JSON files contain the original public content imported into SQLite.
- Images and videos are original copies; the live media is in `../data/assets/`.
- `.private/` contains the original member accounts, administrator settings,
  materials requests, outreach responses, and local migration development
  artifacts. This entire private directory remains ignored by Git.
- `CNAME` and the Google verification HTML are original static hosting files.

To initialize an empty database from these sources, run this from the project
root:

```powershell
.\.venv\Scripts\python manage.py migrate --source legacy
```

Keep the private source files private when transferring this archive. Normal
Flask startup and Coolify deployment use the live data folder. Editing archived
files does not update the live website. Archived development scripts may refer
to their original locations; use the current root commands for normal work.
