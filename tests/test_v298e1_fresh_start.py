import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from services.fresh_start import bootstrap
from services.railway_migration import MigrationError, fresh_verified, migration_verified, snapshot_counts
from services.production_cutover import approved, backup

class FreshStart(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/'new'/'gutter_saints.db'
        self.env=patch.dict(os.environ,{'BOWLING_FRESH_START':'1','BOWLING_DATA_READY':'0',
                                        'RAILWAY_RUN_BOT':'0','BOWLING_LOCAL_BOT_STOPPED':'0'})
        self.env.start()
        self.addCleanup(self.env.stop)
    def test_explicit_only(self):
        with patch.dict(os.environ,{'BOWLING_FRESH_START':'0'}):
            self.assertFalse(bootstrap(self.db))
        self.assertFalse(self.db.exists())
    def test_empty_schema_is_verified_but_not_approved(self):
        self.assertTrue(bootstrap(self.db))
        self.assertTrue(fresh_verified(self.db))
        self.assertTrue(migration_verified(self.db))
        self.assertEqual(snapshot_counts(self.db)['bowlers'],0)
        self.assertFalse(approved(self.db))
        with patch.dict(os.environ,{'BOWLING_LOCAL_BOT_STOPPED':'1'}):
            self.assertTrue(approved(self.db))
    def test_restart_never_resets_existing_players(self):
        bootstrap(self.db)
        with sqlite3.connect(self.db) as c:
            c.execute("INSERT INTO bowlers(name,owner_id,rank,accuracy,style,flair,consistency,spin,nerves) VALUES('New player',1,1,20,10,10,20,10,10)")
        with patch.dict(os.environ,{'BOWLING_DATA_READY':'1','RAILWAY_RUN_BOT':'1'}):
            self.assertTrue(bootstrap(self.db))
        self.assertEqual(snapshot_counts(self.db)['bowlers'],1)
    def test_existing_unknown_file_preserved(self):
        self.db.parent.mkdir()
        self.db.write_bytes(b'old data')
        with self.assertRaises(MigrationError):
            bootstrap(self.db)
        self.assertEqual(self.db.read_bytes(),b'old data')
    def test_no_initialization_with_live_flags(self):
        with patch.dict(os.environ,{'RAILWAY_RUN_BOT':'1'}):
            with self.assertRaises(MigrationError):
                bootstrap(self.db)
        self.assertFalse(self.db.exists())
    def test_empty_backup(self):
        bootstrap(self.db)
        self.assertTrue(backup(self.db,self.db.parent/'backup')['verified'])
    def test_identity_mismatch_fails_closed(self):
        bootstrap(self.db)
        with sqlite3.connect(self.db) as c:
            c.execute("UPDATE club_database_identity SET id='different'")
        self.assertFalse(migration_verified(self.db))
