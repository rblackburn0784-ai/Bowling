"""Gutter Saints v2.9.9h1 — migration cutover readiness and private dry-run.

Public states contain only safe booleans and human guidance; never paths, names,
secrets, member IDs, migration manifests, or database rows. The offline drill
creates a disposable synthetic SQLite database and NEVER touches DB_PATH.
"""
import argparse
import json
import os
import sqlite3
import tempfile
from pathlib import Path

from config import DB_PATH
from services import web_oauth
from services.production_cutover import approved
from services.railway_migration import (
    CORE_TABLES, export_private, import_private, migration_verified,
    receipt_path, snapshot_counts, verify_private, MigrationError,
)

VERSION = '2.9.9h1'


def _connected(bot):
    try:
        return bool(bot is not None and bot.is_ready())
    except (AttributeError, RuntimeError):
        return False


def public_status(bot=None, *, db_path=None):
    """Safe to expose on the public website. Does not open an unsafe import API."""
    path = Path(db_path) if db_path is not None else DB_PATH
    records_ready = bool(
        os.getenv('BOWLING_DATA_READY', '0') == '1' and migration_verified(path)
    )
    oauth_ready = bool(records_ready and web_oauth.settings())
    connected = _connected(bot)
    return {
        'version': VERSION,
        'phase': ('discord_connected' if records_ready and connected
                  else 'records_connected' if records_ready
                  else 'preview'),
        'checks': {
            'website': True,
            'player_records': records_ready,
            'account_sign_in': oauth_ready,
            'discord_gateway': connected and records_ready,
        },
        'next_step': (
            'The club is connected. Personal records are available after Discord sign-in.'
            if records_ready and oauth_ready and connected else
            'Complete Discord sign-in configuration and the protected gateway cutover.'
            if records_ready else
            'Initialize a new club or import and verify an existing Bowling database using private operator tools.'
        ),
    }


def operator_status(bot=None, *, db_path=None):
    """Local operator-only status. Still contains no token contents or player rows."""
    path = Path(db_path) if db_path is not None else DB_PATH
    receipt_exists = receipt_path(path).is_file()
    imported = migration_verified(path)
    player_count = None
    if imported:
        try:
            player_count = snapshot_counts(path).get('bowlers')
        except MigrationError:
            imported = False
    worker_requested = os.getenv('RAILWAY_RUN_BOT', '0') == '1'
    token_present = bool(os.getenv('DISCORD_TOKEN'))
    ready_flag = os.getenv('BOWLING_DATA_READY', '0') == '1'
    return {
        'version': VERSION,
        'database_file_present': path.is_file() and not path.is_symlink(),
        'migration_receipt_present': receipt_exists,
        'database_verified': imported,
        'records_enabled': ready_flag,
        'worker_requested': worker_requested,
        'bot_token_configured': token_present,
        'oauth_configured': web_oauth.settings() is not None,
        'player_count': player_count if imported else None,
        'gateway_connected': _connected(bot),
        'cutover_approved': approved(path),
        'technical_gates_ready': imported and ready_flag and worker_requested and token_present and approved(path),
        'manual_checks_required': [
            'Confirm source database is the latest authoritative snapshot',
            'Confirm the original local Discord bot has been stopped',
            'Confirm a restorable independent backup exists',
            'Confirm production is limited to one worker/replica',
        ],
    }


def rehearsal():
    """Completely disposable backup→manifest→restore drill (no production paths).

    Refuses to run if the Railway gateway or migrated database is marked live.
    TemporaryDirectory cleans everything, including test snapshots/receipts.
    """
    if os.getenv('RAILWAY_RUN_BOT', '0') == '1' or os.getenv('BOWLING_DATA_READY', '0') == '1':
        raise MigrationError('Disable the worker and migrated-data gate before a cutover rehearsal')
    with tempfile.TemporaryDirectory(prefix='gutter_saints_cutover_drill_') as folder:
        root = Path(folder)
        source = root / 'synthetic_source.db'
        dest = root / 'restored' / 'gutter_saints.db'
        transfer = root / 'private_transfer'
        with sqlite3.connect(source) as db:
            db.execute('PRAGMA journal_mode=WAL')
            for table in CORE_TABLES:
                db.execute('CREATE TABLE "' + table + '" (id INTEGER PRIMARY KEY, status TEXT)')
            db.execute('CREATE TABLE active_sessions(channel_id INTEGER, state_json TEXT)')
            db.execute("INSERT INTO bowlers(id,status) VALUES (1,'synthetic')")
            db.execute("INSERT INTO games(id,status) VALUES (1,'completed')")
            db.execute("INSERT INTO deliveries(id,status) VALUES (1,'strike')")
            db.execute("INSERT INTO active_sessions VALUES (24,'{\"frame\":6,\"ball\":2}')")
        before = snapshot_counts(source)
        export_private(source, transfer)
        validated = verify_private(transfer / 'gutter_saints.db', transfer / 'manifest.json')
        imported = import_private(
            transfer / 'gutter_saints.db', transfer / 'manifest.json', dest
        )
        after = snapshot_counts(dest)
        with sqlite3.connect(dest) as db:
            saved = json.loads(db.execute('SELECT state_json FROM active_sessions').fetchone()[0])
        if not (before == validated == imported['counts'] == after
                and saved == {'frame': 6, 'ball': 2}
                and migration_verified(dest)
                and source.is_file()):
            raise MigrationError('Synthetic rehearsal verification failed')
        try:
            import_private(transfer / 'gutter_saints.db', transfer / 'manifest.json', dest)
        except MigrationError:
            duplicate_refused = True
        else:
            raise MigrationError('Duplicate migration was not refused')
        return {
            'result': 'PASS',
            'synthetic_only': True,
            'existing_player_data_touched': False,
            'snapshot_recovered': True,
            'duplicate_import_refused': duplicate_refused,
            'temp_files_removed_on_return': True,
        }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description='Private readiness audit and synthetic migration rehearsal'
    )
    parser.add_argument('command', choices=('status', 'drill'))
    parser.add_argument('--database', type=Path, default=None,
                        help='Local operator status only. Not used by the synthetic drill.')
    args = parser.parse_args(argv)
    if args.command == 'drill':
        if args.database is not None:
            parser.error('--database is only valid with status')
        try:
            result = rehearsal()
        except MigrationError as exc:
            print(json.dumps({'result': 'REFUSED', 'reason': str(exc)}))
            return 2
    else:
        result = operator_status(db_path=args.database)
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
