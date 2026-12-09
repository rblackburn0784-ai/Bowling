"""Private production cutover approval and verified SQLite backups.

The approval is an operator attestation, not proof that a remote local bot
has stopped. No secrets or private data are exposed over HTTP.
"""
import argparse
import json
import os
from pathlib import Path

from config import DB_PATH
from services.railway_migration import (
    MigrationError, _utc_now, _write_json_atomic, export_private, fresh_verified,
    migration_verified, receipt_path, sha256_file, snapshot_counts, verify_private,
)
from services.worker_lock import DiscordWorkerLock, WorkerAlreadyRunning

FORMAT = 'gutter-saints-cutover-v1'


def approval_path(database=DB_PATH):
    return Path(database).parent / 'cutover_approval.json'


def _offline():
    if any(os.getenv(k, '0') == '1' for k in ('BOWLING_DATA_READY', 'RAILWAY_RUN_BOT')):
        raise MigrationError('Both hosted data and worker flags must be disabled')


def _receipt_digest(database):
    path = receipt_path(database)
    if not path.is_file() or path.is_symlink():
        raise MigrationError('Verified migration receipt required')
    return sha256_file(path)


def approved(database=DB_PATH):
    """Fail closed on missing/invalid approval or replaced migration receipt."""
    database = Path(database)
    if fresh_verified(database):
        return os.getenv('BOWLING_FRESH_START') == '1' and os.getenv('BOWLING_LOCAL_BOT_STOPPED') == '1'
    path = approval_path(database)
    try:
        if not path.is_file() or path.is_symlink():
            return False
        obj = json.loads(path.read_text(encoding='utf-8'))
        return (
            isinstance(obj, dict) and obj.get('format') == FORMAT
            and obj.get('receipt_sha256') == _receipt_digest(database)
            and obj.get('source_stopped') is True
            and obj.get('independent_backup_confirmed') is True
            and obj.get('single_replica_confirmed') is True
            and migration_verified(database)
        )
    except (OSError, ValueError, TypeError):
        return False


def approve(database, transfer, *, source_stopped=False,
            independent_backup=False, single_replica=False):
    """Attest manual checks and bind approval to this specific imported receipt.

    Must run before activation, while no writer holds the shared volume lock.
    The transfer must be the same snapshot recorded in the import receipt.
    """
    database, transfer = Path(database), Path(transfer)
    _offline()
    if not all((source_stopped, independent_backup, single_replica)):
        raise MigrationError('All three manual cutover confirmations are required')
    if not database.parent.is_dir():
        raise MigrationError('Database directory does not exist')
    with DiscordWorkerLock(database.parent / 'discord-worker.lock'):
        _offline()
        if not migration_verified(database):
            raise MigrationError('Verified database required')
        path = approval_path(database)
        if path.is_symlink():
            raise MigrationError('Approval path is a symbolic link')
        counts = verify_private(transfer / 'gutter_saints.db', transfer / 'manifest.json')
        receipt = json.loads(receipt_path(database).read_text(encoding='utf-8'))
        if (sha256_file(transfer / 'gutter_saints.db') != receipt['sha256']
                or counts != receipt['counts'] or counts != snapshot_counts(database)):
            raise MigrationError('Imported database does not match the verified transfer counts and receipt')
        _write_json_atomic(path, {
            'format': FORMAT, 'receipt_sha256': _receipt_digest(database),
            'approved_at': _utc_now(), 'source_stopped': True,
            'independent_backup_confirmed': True, 'single_replica_confirmed': True,
        })
        if not approved(database):
            raise MigrationError('Approval validation failed')
    return {'approved': True, 'worker_started': False}


def revoke(database=DB_PATH):
    database = Path(database)
    _offline()
    if not database.parent.is_dir():
        raise MigrationError('Database directory does not exist')
    with DiscordWorkerLock(database.parent / 'discord-worker.lock'):
        _offline()
        approval_path(database).unlink(missing_ok=True)
    return {'approved': False, 'worker_started': False}


def backup(database, output):
    """Online SQLite snapshot with manifest verification; never overwrite."""
    database, output = Path(database), Path(output)
    if not migration_verified(database):
        raise MigrationError('Verified imported database required for production backup')
    export_private(database, output, allow_empty=fresh_verified(database))
    verify_private(output / 'gutter_saints.db', output / 'manifest.json')
    return {'verified': True}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=DB_PATH)
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('status')
    a = sub.add_parser('approve')
    a.add_argument('--transfer', type=Path, required=True)
    a.add_argument('--source-stopped', action='store_true')
    a.add_argument('--independent-backup', action='store_true')
    a.add_argument('--single-replica', action='store_true')
    sub.add_parser('revoke')
    b = sub.add_parser('backup')
    b.add_argument('--output', type=Path, required=True)
    v = sub.add_parser('verify-backup')
    v.add_argument('--transfer', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'approve':
            result = approve(args.database, args.transfer, source_stopped=args.source_stopped,
                             independent_backup=args.independent_backup,
                             single_replica=args.single_replica)
        elif args.command == 'revoke':
            result = revoke(args.database)
        elif args.command == 'backup':
            result = backup(args.database, args.output)
        elif args.command == 'verify-backup':
            verify_private(args.transfer / 'gutter_saints.db', args.transfer / 'manifest.json')
            result = {'verified': True}
        else:
            result = {'approved': approved(args.database),
                      'database_verified': migration_verified(args.database)}
    except (MigrationError, WorkerAlreadyRunning, OSError, ValueError) as exc:
        print(json.dumps({'result': 'REFUSED', 'reason': str(exc)}))
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
