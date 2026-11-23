"""Consistent folder backups and verified restore into an empty directory."""
import hashlib
import json
import os
import shutil
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from .db import connect, storage_lock

#For the parts ordering sheet, autofill the email and make sure it cannot be changed manually by typing in the form. Use the email used when logging in.

def digest(path):
    result=hashlib.sha256()
    with path.open('rb') as source:
        while chunk:=source.read(1024*1024): result.update(chunk)
    return result.hexdigest()


def database_snapshot(source_path, destination):
    """Create a standalone SQLite file; the caller coordinates write access."""
    source = connect(source_path)
    target = connect(destination)
    try:
        source.backup(target)
        if target.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
            raise ValueError('Database integrity check failed.')
        if target.execute('PRAGMA foreign_key_check').fetchone():
            raise ValueError('Database relationships failed their integrity check.')
        versions = [row[0] for row in target.execute('SELECT version FROM schema_migrations ORDER BY version')]
        target.execute('PRAGMA journal_mode=DELETE')
        return versions
    finally:
        target.close()
        source.close()


def create_database_backup(data_dir, output):
    data_dir, output = Path(data_dir).resolve(), Path(output).resolve()
    if output == data_dir or data_dir in output.parents:
        raise ValueError('Save the backup outside the live data directory.')
    if output.exists():
        raise ValueError('The backup output already exists. Choose a new filename.')
    output.parent.mkdir(parents=True, exist_ok=True)
    with storage_lock(data_dir), tempfile.TemporaryDirectory(prefix='surf-db-', dir=output.parent) as temporary:
        snapshot = Path(temporary) / 'site.sqlite3'
        database_snapshot(data_dir / 'site.sqlite3', snapshot)
        os.replace(snapshot, output)
        output.chmod(0o600)
    return output


def create_backup(data_dir, output):
    data_dir=Path(data_dir).resolve()
    output=Path(output).resolve()
    if output==data_dir or data_dir in output.parents:
        raise ValueError('Save the backup outside the live data directory.')
    if output.exists(): raise ValueError('The backup output already exists. Choose a new filename.')
    output.parent.mkdir(parents=True,exist_ok=True)
    with storage_lock(data_dir), tempfile.TemporaryDirectory(prefix='surf-backup-',dir=output.parent) as temporary:
        snapshot=Path(temporary)/'data'
        snapshot.mkdir()
        versions=database_snapshot(data_dir/'site.sqlite3', snapshot/'site.sqlite3')
        if (data_dir/'assets').exists(): shutil.copytree(data_dir/'assets',snapshot/'assets')
        shutil.copy2(data_dir/'secrets.json',snapshot/'secrets.json')
        manifest={'format':1,'created_at':datetime.now(timezone.utc).isoformat(),'schema_versions':versions,'files':{path.relative_to(snapshot).as_posix():digest(path) for path in snapshot.rglob('*') if path.is_file()}}
        (snapshot/'manifest.json').write_text(json.dumps(manifest,indent=2),encoding='utf-8')
        pending=Path(temporary)/'backup.tar.gz'
        with tarfile.open(pending,'w:gz') as archive:
            archive.add(snapshot,arcname='data')
        os.replace(pending,output)
        output.chmod(0o600)
    return output


def restore_backup(archive_path,destination):
    destination=Path(destination).resolve()
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise ValueError('Restore destination must be empty. Live data will not be overwritten.')
    destination.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='surf-restore-',dir=destination.parent) as temporary:
        temporary=Path(temporary)
        with tarfile.open(archive_path,'r:gz') as archive:
            for member in archive.getmembers():
                parts=Path(member.name).parts
                if '\\' in member.name or not parts or parts[0]!='data' or '..' in parts or member.name.startswith('/') or not (member.isdir() or member.isfile()):
                    raise ValueError('Unsafe file in backup archive.')
                path=(temporary/member.name).resolve()
                if temporary not in path.parents: raise ValueError('Invalid backup path.')
                if member.isdir(): path.mkdir(parents=True,exist_ok=True)
                else:
                    path.parent.mkdir(parents=True,exist_ok=True)
                    with archive.extractfile(member) as source, path.open('xb') as target:
                        shutil.copyfileobj(source,target)
        snapshot=temporary/'data'
        manifest=json.loads((snapshot/'manifest.json').read_text(encoding='utf-8'))
        if manifest.get('format')!=1: raise ValueError('Unsupported backup format.')
        actual={path.relative_to(snapshot).as_posix():digest(path) for path in snapshot.rglob('*') if path.is_file() and path.name!='manifest.json'}
        if actual!=manifest['files']: raise ValueError('Backup checksums do not match.')
        secret=json.loads((snapshot/'secrets.json').read_text(encoding='utf-8'))
        if not isinstance(secret.get('session_secret'),str) or len(secret['session_secret'])<32: raise ValueError('Invalid signing secret in backup.')
        connection=connect(snapshot/'site.sqlite3')
        try:
            if connection.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or connection.execute('PRAGMA foreign_key_check').fetchone(): raise ValueError('Invalid database in backup.')
            for row in connection.execute('SELECT path FROM assets'):
                path=(snapshot/row[0]).resolve()
                if snapshot not in path.parents or not path.is_file(): raise ValueError('A database media reference is missing from the backup.')
        finally: connection.close()
        (snapshot/'manifest.json').unlink()
        if destination.exists(): destination.rmdir()  # Empty directory only; never recursive.
        os.replace(snapshot,destination)
        (destination/'secrets.json').chmod(0o600)
    return destination
