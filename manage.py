"""Run migration/backup commands without putting any credentials in source."""
import argparse
import json
from pathlib import Path


def main():
    parser=argparse.ArgumentParser()
    commands=parser.add_subparsers(dest='command',required=True)
    migration=commands.add_parser('migrate')
    migration.add_argument('--source',default=str(Path(__file__).resolve().parent / 'legacy'))
    backup=commands.add_parser('backup')
    backup.add_argument('--output',required=True)
    restore=commands.add_parser('restore')
    restore.add_argument('archive')
    restore.add_argument('--destination',required=True)
    args=parser.parse_args()
    if args.command=='restore':
        from app.backup import restore_backup
        print(restore_backup(args.archive,args.destination))
        return
    from app import create_app
    app=create_app()
    with app.app_context():
        if args.command=='migrate':
            from app.migration import import_legacy
            print(json.dumps(import_legacy(args.source),indent=2))
        else:
            from app.backup import create_backup
            print(create_backup(app.config['DATA_DIR'],args.output))


if __name__=='__main__': main()
