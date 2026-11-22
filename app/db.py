"""SQLite connections and versioned schema updates."""
import sqlite3
from pathlib import Path
from flask import current_app, g
from filelock import FileLock


def connect(path):
    connection = sqlite3.connect(str(path), timeout=30, isolation_level=None)
    connection.row_factory = sqlite3.Row
    connection.execute('PRAGMA foreign_keys=ON')
    connection.execute('PRAGMA busy_timeout=30000')
    return connection


def get_db():
    if 'db' not in g:
        g.db = connect(current_app.config['DATABASE'])
    return g.db


def storage_lock(directory=None):
    directory = Path(directory or current_app.config['DATA_DIR'])
    return FileLock(str(directory / '.write.lock'), timeout=30)


def initialize(directory):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    with storage_lock(directory):
        connection = connect(directory / 'site.sqlite3')
        try:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.execute('CREATE TABLE IF NOT EXISTS schema_migrations (version TEXT PRIMARY KEY, applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)')
            applied = {row[0] for row in connection.execute('SELECT version FROM schema_migrations')}
            for path in sorted((Path(__file__).resolve().parent.parent / 'migrations').glob('*.sql')):
                if path.name not in applied:
                    sql = path.read_text(encoding='utf-8')
                    try:
                        connection.executescript('BEGIN IMMEDIATE;\n' + sql + "\nINSERT INTO schema_migrations(version) VALUES ('" + path.name.replace("'", "''") + "');\nCOMMIT;")
                    except Exception:
                        if connection.in_transaction:
                            connection.rollback()
                        raise
        finally:
            connection.close()


def close_db(error=None):
    connection = g.pop('db', None)
    if connection is not None:
        if connection.in_transaction:
            connection.rollback()
        connection.close()
