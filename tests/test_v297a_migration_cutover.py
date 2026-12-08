"""v2.9.7a: safe private player-history migration and Railway cutover gates."""
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services import railway_migration as migrate
from services.worker_lock import DiscordWorkerLock, WorkerAlreadyRunning
from services import public_site


class MigrationRoundTrip(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root/'old_bowling.db'
        self.dest = self.root/'railway'/'gutter_saints.db'
        with sqlite3.connect(self.source) as db:
            db.execute('PRAGMA journal_mode=WAL')
            for table in migrate.CORE_TABLES:
                db.execute('CREATE TABLE "'+table+'" (id INTEGER PRIMARY KEY, status TEXT)')
            db.execute('CREATE TABLE active_sessions(channel_id INTEGER, state_json TEXT)')
            db.execute("INSERT INTO bowlers VALUES (1,'R')")
            db.execute("INSERT INTO games VALUES (3,'completed')")
            db.execute("INSERT INTO deliveries VALUES (7,'X')")
            db.execute('INSERT INTO active_sessions VALUES (?,?)',(42,'{"frame":6,"ball":2}'))
        self.transfer = self.root/'private_transfer'

    def _export(self):
        return migrate.export_private(self.source,self.transfer)

    def _import(self, replace=False):
        with patch.dict(os.environ,{'RAILWAY_RUN_BOT':'0','BOWLING_DATA_READY':'0'}):
            return migrate.import_private(
                self.transfer/'gutter_saints.db',self.transfer/'manifest.json',
                self.dest,replace=replace
            )

    def test_export_import_preserves_bowlers_matches_and_recovery_state(self):
        original = migrate.snapshot_counts(self.source)
        manifest = self._export()
        self.assertEqual(manifest['counts'],original)
        self.assertFalse(migrate.migration_verified(self.dest))
        self.assertEqual(migrate.verify_private(
            self.transfer/'gutter_saints.db',self.transfer/'manifest.json'),original)
        result = self._import()
        self.assertEqual(result['counts'],original)
        self.assertTrue(migrate.migration_verified(self.dest))
        with sqlite3.connect(self.dest) as db:
            state=db.execute('SELECT state_json FROM active_sessions').fetchone()[0]
        self.assertEqual(json.loads(state),{'frame':6,'ball':2})
        self.assertEqual(migrate.snapshot_counts(self.dest), original)
        self.assertTrue(self.source.exists())

    def test_valid_receipt_survives_normal_bowling_progress(self):
        self._export();self._import()
        with sqlite3.connect(self.dest) as db:
            db.execute("INSERT INTO games VALUES (4,'completed')")
        self.assertTrue(migrate.migration_verified(self.dest))

    def test_an_unimported_or_empty_database_cannot_start_bot(self):
        self.assertFalse(migrate.migration_verified(self.dest))
        self.dest.parent.mkdir()
        with sqlite3.connect(self.dest) as db:
            for table in migrate.CORE_TABLES:
                db.execute('CREATE TABLE "'+table+'" (id INTEGER PRIMARY KEY)')
        self.assertFalse(migrate.migration_verified(self.dest))
        with patch.object(public_site,'DB_PATH',self.dest), patch.dict(os.environ,{'BOWLING_DATA_READY':'1'}):
            self.assertFalse(public_site.migration_ready())

    def test_corrupted_transfer_or_modified_manifest_refuses_import(self):
        self._export()
        with open(self.transfer/'gutter_saints.db','ab') as out:
            out.write(b'modification after export')
        with self.assertRaises(migrate.MigrationError):
            self._import()
        self.assertFalse(self.dest.exists())

    def test_manifest_has_counts_but_never_names_or_tokens(self):
        self._export()
        manifest=(self.transfer/'manifest.json').read_text(encoding='utf-8')
        self.assertNotIn('DISCORD_TOKEN',manifest)
        self.assertNotIn('old_bowling.db',manifest)
        self.assertIn('sha256',manifest)
        self.assertEqual(migrate._load_manifest(self.transfer/'manifest.json')['database'],'gutter_saints.db')

    def test_import_refuses_to_replace_existing_without_explicit_flag(self):
        self._export();self._import()
        with self.assertRaisesRegex(migrate.MigrationError,'--replace'):
            self._import()
        with sqlite3.connect(self.dest) as db:
            db.execute("INSERT INTO games VALUES (12,'completed')")
        result=self._import(replace=True)
        self.assertIsNotNone(result['prior_backup'])
        self.assertTrue(Path(result['prior_backup']).is_file())
        self.assertTrue(migrate.migration_verified(self.dest))
        with sqlite3.connect(result['prior_backup']) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM games').fetchone()[0],2)
        self.assertEqual(migrate.snapshot_counts(self.dest)['games'],1)

    def test_import_is_disabled_when_bowling_gateway_or_data_ready(self):
        self._export()
        with patch.dict(os.environ,{'RAILWAY_RUN_BOT':'1','BOWLING_DATA_READY':'0'}):
            with self.assertRaisesRegex(migrate.MigrationError,'Disable'):
                migrate.import_private(self.transfer/'gutter_saints.db',
                    self.transfer/'manifest.json',self.dest)
        with patch.dict(os.environ,{'RAILWAY_RUN_BOT':'0','BOWLING_DATA_READY':'1'}):
            with self.assertRaisesRegex(migrate.MigrationError,'BOWLING_DATA_READY=0'):
                migrate.import_private(self.transfer/'gutter_saints.db',
                    self.transfer/'manifest.json',self.dest)
        self.assertFalse(self.dest.exists())

    def test_receipt_removed_or_truncated_prevents_cutover(self):
        self._export();self._import()
        receipt=migrate.receipt_path(self.dest)
        receipt.write_text('{}',encoding='utf-8')
        self.assertFalse(migrate.migration_verified(self.dest))
        receipt.unlink()
        self.assertFalse(migrate.migration_verified(self.dest))

    def test_export_refuses_to_overwrite_previous_backup(self):
        self._export()
        with self.assertRaises(migrate.MigrationError):
            self._export()

    def test_database_snapshot_integrity_detects_bad_sqlite(self):
        # Use a distinct corrupt file: our source database uses WAL recovery,
        # so replacing its main file alone may legitimately read saved WAL pages.
        bad = self.root / 'corrupt.db'
        bad.write_bytes(b'not sqlite')
        with self.assertRaises(migrate.MigrationError):
            migrate.snapshot_counts(bad)

    def test_export_detects_wal_transactions_without_raw_file_copy(self):
        self._export()
        with sqlite3.connect(self.transfer/'gutter_saints.db') as db:
            row=db.execute('SELECT state_json FROM active_sessions').fetchone()
            self.assertEqual(json.loads(row[0])['frame'],6)

    def test_private_cli_inspect_and_verify(self):
        self._export()
        self.assertEqual(migrate.main(['inspect','--source',str(self.source)]),0)
        self.assertEqual(migrate.main(['verify','--source',str(self.transfer/'gutter_saints.db'),
                                        '--manifest',str(self.transfer/'manifest.json')]),0)
        self.assertEqual(migrate.main(['ready','--database',str(self.dest)]),2)


class GatewaySingleWorkerTests(unittest.TestCase):
    def test_single_worker_lock_prevents_duplicate_gateway(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/'lock'
            first=DiscordWorkerLock(path)
            second=DiscordWorkerLock(path)
            with first:
                with self.assertRaises(WorkerAlreadyRunning):
                    second.acquire()
            with second:
                self.assertTrue(path.is_file())
            self.assertIsNone(second.file)

    def test_web_routes_have_no_private_upload_or_import_endpoint(self):
        from services.public_site import create_public_app
        app=create_public_app(None)
        paths={resource.canonical for resource in app.router.resources()
               if hasattr(resource,'canonical')}
        self.assertNotIn('/upload',paths)
        self.assertNotIn('/api/v1/import',paths)
        self.assertNotIn('/admin/migrate',paths)


if __name__=='__main__':
    unittest.main()
