"""Explicit new-club bootstrap. Never adopts or deletes an existing database."""
import os
import sqlite3
import uuid
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from contextlib import closing

from config import DB_PATH
from storage import database as storage
from services.railway_migration import (
    MigrationError, FRESH_FORMAT, _utc_now, _write_json_atomic, fresh_verified,
    receipt_path, snapshot_counts,
)
from services.worker_lock import DiscordWorkerLock


def bootstrap(database=DB_PATH):
    database = Path(database)
    if os.getenv('BOWLING_FRESH_START') != '1':
        return False
    database.parent.mkdir(parents=True, exist_ok=True)
    with DiscordWorkerLock(database.parent / 'discord-worker.lock'):
        if fresh_verified(database):
            return True
        if any(os.getenv(k) == '1' for k in ('BOWLING_DATA_READY','RAILWAY_RUN_BOT')):
            raise MigrationError('Disable both live flags before fresh initialization')
        for path in (database, receipt_path(database),
                     Path(str(database)+'-wal'), Path(str(database)+'-shm')):
            if path.exists() or path.is_symlink():
                raise MigrationError('Existing database or receipt found; use a new empty data directory')
        # Build the full production schema in a private staging directory.
        # This runs before the web server or gateway starts.
        with TemporaryDirectory(prefix='.fresh-', dir=database.parent) as tmp:
            target = Path(tmp) / database.name
            with patch.object(storage, 'DB_PATH', target):
                storage.init_db()
            identity = uuid.uuid4().hex
            with closing(sqlite3.connect(target)) as conn:
                conn.execute('CREATE TABLE club_database_identity (id TEXT PRIMARY KEY)')
                conn.execute('INSERT INTO club_database_identity VALUES (?)', (identity,))
                conn.commit()
                conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                conn.execute('PRAGMA journal_mode=DELETE')
            counts = snapshot_counts(target)
            if not counts or any(counts.values()):
                raise MigrationError('Fresh database must have zero game and player records')
            # Atomic no-overwrite publication on the same filesystem.
            os.link(target, database)
            _write_json_atomic(receipt_path(database), {
                'format':FRESH_FORMAT, 'database':database.name, 'identity':identity,
                'counts':counts, 'initialized_at':_utc_now(),
            })
        if not fresh_verified(database):
            raise MigrationError('Fresh database validation failed')
    return True
