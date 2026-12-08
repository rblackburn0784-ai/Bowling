"""v2.9.8c: production attestation and verified backup gates."""
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services import production_cutover as c
from services import railway_migration as m
from services.worker_lock import DiscordWorkerLock, WorkerAlreadyRunning


class CutoverTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.env = patch.dict(os.environ, {'BOWLING_DATA_READY': '0', 'RAILWAY_RUN_BOT': '0'})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.root = Path(self.tmp.name)
        source = self.root / 'source.db'
        self.db = self.root / 'host' / 'gutter_saints.db'
        self.transfer = self.root / 'transfer'
        with sqlite3.connect(source) as con:
            for table in m.CORE_TABLES:
                con.execute('CREATE TABLE "' + table + '" (id INTEGER PRIMARY KEY)')
            con.execute('INSERT INTO bowlers VALUES (1)')
        m.export_private(source, self.transfer)
        m.import_private(self.transfer / 'gutter_saints.db', self.transfer / 'manifest.json', self.db)

    def approve(self):
        return c.approve(self.db, self.transfer, source_stopped=True,
                         independent_backup=True, single_replica=True)

    def test_receipt_alone_is_not_authorization(self):
        self.assertTrue(m.migration_verified(self.db))
        self.assertFalse(c.approved(self.db))

    def test_manual_attestation_required(self):
        with self.assertRaises(m.MigrationError):
            c.approve(self.db, self.transfer, source_stopped=True)
        self.assertFalse(c.approved(self.db))

    def test_approval_persists_after_game_writes(self):
        self.assertTrue(self.approve()['approved'])
        with sqlite3.connect(self.db) as con:
            con.execute('INSERT INTO games VALUES (1)')
        self.assertTrue(c.approved(self.db))

    def test_receipt_change_invalidates_approval(self):
        self.approve()
        path = m.receipt_path(self.db)
        data = json.loads(path.read_text())
        data['imported_at'] = 'changed'
        path.write_text(json.dumps(data))
        self.assertFalse(c.approved(self.db))

    def test_reimport_same_snapshot_invalidates_approval(self):
        self.approve()
        m.import_private(self.transfer / 'gutter_saints.db',
                         self.transfer / 'manifest.json', self.db, replace=True)
        self.assertFalse(c.approved(self.db))

    def test_invalid_approval_fails_closed(self):
        c.approval_path(self.db).write_text('invalid')
        self.assertFalse(c.approved(self.db))

    def test_modified_transfer_refused(self):
        path = self.transfer / 'manifest.json'
        data = json.loads(path.read_text())
        data['sha256'] = '0' * 64
        path.write_text(json.dumps(data))
        with self.assertRaises(m.MigrationError):
            self.approve()
        self.assertFalse(c.approved(self.db))

    def test_changed_counts_refused(self):
        with sqlite3.connect(self.db) as con:
            con.execute('INSERT INTO games VALUES (1)')
        with self.assertRaises(m.MigrationError):
            self.approve()

    def test_live_flags_refuse_approval_and_revocation(self):
        self.approve()
        for key in ('BOWLING_DATA_READY', 'RAILWAY_RUN_BOT'):
            with patch.dict(os.environ, {key: '1'}):
                with self.assertRaises(m.MigrationError):
                    self.approve()
                with self.assertRaises(m.MigrationError):
                    c.revoke(self.db)
        self.assertTrue(c.approved(self.db))

    def test_worker_lock_refuses_approval(self):
        with DiscordWorkerLock(self.db.parent / 'discord-worker.lock'):
            with self.assertRaises(WorkerAlreadyRunning):
                self.approve()

    def test_revocation(self):
        self.approve()
        c.revoke(self.db)
        self.assertFalse(c.approved(self.db))

    def test_backup_is_verified_and_non_overwriting(self):
        self.approve()
        with sqlite3.connect(self.db) as con:
            con.execute('INSERT INTO games VALUES (1)')
        dest = self.root / 'backup'
        with patch.dict(os.environ, {'RAILWAY_RUN_BOT': '1', 'BOWLING_DATA_READY': '1'}):
            self.assertTrue(c.backup(self.db, dest)['verified'])
            with self.assertRaises(m.MigrationError):
                c.backup(self.db, dest)
        self.assertEqual(m.verify_private(dest / 'gutter_saints.db', dest / 'manifest.json')['games'], 1)
        self.assertTrue(c.approved(self.db))


if __name__ == '__main__':
    unittest.main()
