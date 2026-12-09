"""Gutter Saints v2.9.7a: private, audited SQLite cutover tooling.

This module never exposes a database over HTTP or commits it to Git.
Export uses SQLite's online backup API, preserving WAL transactions.
Import is intentionally offline, validates the whole backup, performs an
atomic replacement and saves a migration receipt needed for hosted startup.
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

from config import DB_PATH

FORMAT = 'gutter-saints-migration-v1'
RECEIPT_NAME = 'migration_receipt.json'
FRESH_FORMAT = 'gutter-saints-fresh-v1'
CORE_TABLES = ('bowlers', 'games', 'deliveries', 'bowler_stats', 'tournaments')
COUNT_TABLES = CORE_TABLES + (
    'teams', 'game_results', 'match_snapshots', 'active_sessions',
    'achievements', 'awards', 'game_finalizations', 'league_seasons',
)
HASH_RE = re.compile(r'[0-9a-f]{64}\Z')


class MigrationError(ValueError):
    """An intentionally aborted data migration; never remove the source."""


def _utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def _uri(path):
    return Path(path).resolve().as_uri() + '?mode=ro'


def _read_database(path):
    path = Path(path)
    if not path.is_file() or path.is_symlink():
        raise MigrationError('SQLite source is missing or is a symbolic link')
    return sqlite3.connect(_uri(path), uri=True, timeout=20)


def snapshot_counts(path, require_core=True):
    """Read-only integrity verification. No schema changes or PII in output."""
    try:
        with closing(_read_database(path)) as conn:
            result = conn.execute('PRAGMA quick_check').fetchone()
            if not result or result[0] != 'ok':
                raise MigrationError('SQLite quick_check failed')
            failures = conn.execute('PRAGMA foreign_key_check').fetchone()
            if failures:
                raise MigrationError('SQLite foreign key verification failed')
            existing = {row[0] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
            if require_core and not set(CORE_TABLES).issubset(existing):
                missing = sorted(set(CORE_TABLES) - existing)
                raise MigrationError('Missing required bowling tables: ' + ', '.join(missing))
            return {table: int(conn.execute(
                'SELECT COUNT(*) FROM "' + table + '"'
            ).fetchone()[0]) for table in COUNT_TABLES if table in existing}
    except (sqlite3.Error, OSError) as exc:
        raise MigrationError('Cannot read or validate SQLite database') from exc


def sha256_file(path):
    hash_obj = hashlib.sha256()
    with open(path, 'rb') as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            hash_obj.update(chunk)
    return hash_obj.hexdigest()


def _write_json_atomic(path, value):
    path = Path(path)
    temporary = path.with_name('.' + path.name + '.' + uuid.uuid4().hex + '.tmp')
    try:
        with open(temporary, 'x', encoding='utf-8') as handle:
            json.dump(value, handle, indent=2, sort_keys=True)
            handle.write('\n')
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def _backup(source, target):
    """SQLite online backup preserves a consistent view of live WAL data."""
    target = Path(target)
    if target.exists():
        raise MigrationError('Refusing to overwrite a backup: ' + str(target))
    with closing(_read_database(source)) as src:
        with closing(sqlite3.connect(target)) as dst:
            src.backup(dst, pages=200, sleep=0.05)
            dst.execute('PRAGMA journal_mode=DELETE')
            dst.commit()
    snapshot_counts(target)


def export_private(source, output_directory, *, allow_empty=False):
    """Create a standalone transfer directory; source remains untouched."""
    source, folder = Path(source), Path(output_directory)
    if folder.exists():
        raise MigrationError('Export directory already exists; select a new path')
    original = snapshot_counts(source)
    if original.get('bowlers', 0) < 1 and not allow_empty:
        raise MigrationError('No existing bowlers found; refusing an empty-player export')
    folder.mkdir(parents=True, mode=0o700)
    db = folder / 'gutter_saints.db'
    try:
        _backup(source, db)
        exported = snapshot_counts(db)
        if original != exported:
            raise MigrationError('Database changed during export; take a fresh snapshot')
        manifest = {
            'format': FORMAT, 'created_at': _utc_now(), 'database': db.name,
            'sha256': sha256_file(db), 'counts': exported,
        }
        _write_json_atomic(folder / 'manifest.json', manifest)
        return manifest
    except BaseException:
        for child in folder.iterdir():
            if child.is_file():
                child.unlink()
        folder.rmdir()
        raise


def _load_manifest(path):
    try:
        obj = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeError) as exc:
        raise MigrationError('Transfer manifest is missing or invalid') from exc
    if not isinstance(obj, dict) or obj.get('format') != FORMAT or obj.get('database') != 'gutter_saints.db':
        raise MigrationError('Unknown bowling transfer manifest')
    if not isinstance(obj.get('sha256'), str) or not HASH_RE.fullmatch(obj['sha256']):
        raise MigrationError('Transfer checksum is missing or malformed')
    if not isinstance(obj.get('counts'), dict):
        raise MigrationError('Transfer counts are invalid')
    if any(k not in COUNT_TABLES or type(v) is not int or v < 0
           for k, v in obj['counts'].items()):
        raise MigrationError('Transfer count values are invalid')
    return obj


def verify_private(source, manifest_path):
    manifest = _load_manifest(manifest_path)
    src = Path(source)
    if src.name != manifest['database']:
        raise MigrationError('Database filename differs from transfer manifest')
    counts = snapshot_counts(src)
    if counts != manifest['counts'] or sha256_file(src) != manifest['sha256']:
        raise MigrationError('Transfer backup does not match manifest; aborting')
    return counts


def receipt_path(database_path):
    return Path(database_path).parent / RECEIPT_NAME


def fresh_verified(database_path=DB_PATH):
    """Verify the durable identity of an explicitly initialized empty club."""
    db = Path(database_path)
    receipt = receipt_path(db)
    try:
        if not receipt.is_file() or receipt.is_symlink():
            return False
        info = json.loads(receipt.read_text(encoding='utf-8'))
        if (not isinstance(info, dict) or info.get('format') != FRESH_FORMAT
                or info.get('database') != db.name
                or not isinstance(info.get('identity'), str)
                or not re.fullmatch(r'[0-9a-f]{32}', info['identity'])
                or not isinstance(info.get('counts'), dict)
                or not all(info['counts'].get(t) == 0 for t in CORE_TABLES)):
            return False
        snapshot_counts(db)
        with closing(_read_database(db)) as conn:
            rows = conn.execute('SELECT id FROM club_database_identity LIMIT 2').fetchall()
        return rows == [(info['identity'],)]
    except (OSError, ValueError, TypeError, sqlite3.Error):
        return False


def migration_verified(database_path=DB_PATH):
    """Guard Railway startup; receipt survives subsequent legitimate writes."""
    db = Path(database_path)
    if fresh_verified(db):
        return True
    receipt = receipt_path(db)
    if not receipt.is_file() or receipt.is_symlink():
        return False
    try:
        info = json.loads(receipt.read_text(encoding='utf-8'))
        if (not isinstance(info, dict) or info.get('format') != FORMAT
                or info.get('database') != db.name or not HASH_RE.fullmatch(info.get('sha256', ''))
                or not isinstance(info.get('counts'), dict)):
            return False
        current = snapshot_counts(db)
        for table in CORE_TABLES:
            if table not in current or table not in info['counts']:
                return False
        if info['counts'].get('bowlers', 0) < 1 or current['bowlers'] < 1:
            return False
        return True
    except (OSError, ValueError, TypeError, MigrationError):
        return False


def import_private(source, manifest_path, destination=DB_PATH, replace=False):
    """Import from a private transfer directory into a stopped, mounted DB."""
    if os.getenv('RAILWAY_RUN_BOT', '0') == '1':
        raise MigrationError('Disable the Railway Discord worker before importing')
    if os.getenv('BOWLING_DATA_READY', '0') == '1':
        raise MigrationError('Set BOWLING_DATA_READY=0 before replacing the database')
    src, dest = Path(source), Path(destination)
    if src.resolve() == dest.resolve():
        raise MigrationError('Source and destination must differ')
    expected = verify_private(src, manifest_path)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_symlink() or receipt_path(dest).is_symlink():
        raise MigrationError('Destination or receipt is a symbolic link')
    if dest.exists() and not replace:
        raise MigrationError('Destination exists; replacement requires --replace')
    for extension in ('-wal', '-shm'):
        if Path(str(dest) + extension).exists():
            raise MigrationError('Destination WAL/SHM exists; shut down and checkpoint before import')
    prior = None
    if dest.exists():
        prior_dir = dest.parent / 'backups'
        prior_dir.mkdir(exist_ok=True)
        prior = prior_dir / ('pre_cutover_' + datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S_%f') + '.db')
        _backup(dest, prior)
    temp = dest.with_name('.' + dest.name + '.' + uuid.uuid4().hex + '.import')
    try:
        _backup(src, temp)
        counts = snapshot_counts(temp)
        if counts != expected:
            raise MigrationError('Imported snapshot counts do not match the source')
        info = {
            'format': FORMAT, 'database': dest.name,
            'sha256': sha256_file(src), 'counts': counts,
            'imported_at': _utc_now(), 'import_id': uuid.uuid4().hex,
        }
        receipt_path(dest).unlink(missing_ok=True)
        os.replace(temp, dest)
        _write_json_atomic(receipt_path(dest), info)
        if not migration_verified(dest):
            raise MigrationError('Post-import validation failed; keep bot disabled')
        return {'counts': counts, 'prior_backup': str(prior) if prior else None}
    finally:
        temp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    export = sub.add_parser('export', help='Create a private offline transfer snapshot')
    export.add_argument('--source', type=Path, default=DB_PATH)
    export.add_argument('--output', type=Path, required=True)
    inspect = sub.add_parser('inspect', help='Validate a local SQLite database')
    inspect.add_argument('--source', type=Path, default=DB_PATH)
    verify = sub.add_parser('verify', help='Compare backup with transfer manifest')
    verify.add_argument('--source', type=Path, required=True)
    verify.add_argument('--manifest', type=Path, required=True)
    imp = sub.add_parser('import', help='Import a validated snapshot; worker must be off')
    imp.add_argument('--source', type=Path, required=True)
    imp.add_argument('--manifest', type=Path, required=True)
    imp.add_argument('--destination', type=Path, default=DB_PATH)
    imp.add_argument('--replace', action='store_true')
    ready = sub.add_parser('ready', help='Check Railway migration receipt and database')
    ready.add_argument('--database', type=Path, default=DB_PATH)
    args = parser.parse_args(argv)
    try:
        if args.command == 'export':
            data = export_private(args.source, args.output)
        elif args.command == 'inspect':
            data = {'counts': snapshot_counts(args.source)}
        elif args.command == 'verify':
            data = {'counts': verify_private(args.source, args.manifest)}
        elif args.command == 'import':
            data = import_private(args.source, args.manifest, args.destination, args.replace)
        else:
            data = {'ready': migration_verified(args.database)}
            if not data['ready']:
                print(json.dumps(data), file=sys.stderr)
                return 2
    except MigrationError as exc:
        print('Migration refused: ' + str(exc), file=sys.stderr)
        return 2
    print(json.dumps(data, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
