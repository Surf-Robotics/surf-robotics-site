"""Explicit import, backup and administration commands."""
import json
from pathlib import Path
import click
from flask import current_app
from .db import get_db, storage_lock


def register(app):
    @app.cli.command('migrate-legacy')
    @click.option('--source',default=str(Path(__file__).resolve().parent.parent / 'legacy'),type=click.Path(exists=True,file_okay=False))
    def migrate(source):
        from .migration import import_legacy
        click.echo(json.dumps(import_legacy(source),indent=2))

    @app.cli.command('backup-data')
    @click.option('--output',required=True,type=click.Path())
    def backup(output):
        from .backup import create_backup
        click.echo(str(create_backup(current_app.config['DATA_DIR'],output)))

    @app.cli.command('restore-data')
    @click.argument('archive',type=click.Path(exists=True,dir_okay=False))
    @click.option('--destination',required=True,type=click.Path())
    def restore(archive,destination):
        from .backup import restore_backup
        click.echo(str(restore_backup(archive,destination)))

    @app.cli.command('set-admin-password')
    @click.password_option(confirmation_prompt=True)
    def admin_password(password):
        from .auth import new_hash
        value=new_hash(password)
        with storage_lock():
            get_db().execute('INSERT INTO administrators(id,password_hash) VALUES(1,?) ON CONFLICT(id) DO UPDATE SET password_hash=excluded.password_hash,session_version=administrators.session_version+1',(value,))
        click.echo('Administrator password saved. Existing administrator sessions have been revoked.')
