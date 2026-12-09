import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from storage import database
from services import rookie_builder,web_account
from services.web_club_ui import _rookie_form
from services.web_oauth import UserSession

A='123456789012345678'
B='234567890123456789'
STATS={k:15 for k in rookie_builder.STATS}
SPRITE='01_cardigan_classic'

class RookieTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/'test.db'
        for p in (patch.object(database,'DB_PATH',self.db),
                  patch.object(web_account,'migration_verified',return_value=True),
                  patch.dict(os.environ,{'BOWLING_DATA_READY':'1','BOWLING_WEB_INTERACTIVE':'1','BOWLING_WEB_CREATE':'1'})):
            p.start();self.addCleanup(p.stop)
        database.init_db()
    def create(self,identity=A,name='Saint',stats=STATS):
        return rookie_builder.create_web_rookie(identity,name,'R',SPRITE,stats,self.db)
    def test_shared_schema_and_rookie_rank(self):
        bid=self.create()
        with sqlite3.connect(self.db) as c:
            self.assertEqual(c.execute('SELECT owner_id,rank FROM bowlers WHERE id=?',(bid,)).fetchone(),(int(A),1))
            self.assertEqual(c.execute('SELECT count(*) FROM bowler_origins').fetchone()[0],1)
            self.assertEqual(c.execute('SELECT count(*) FROM bowler_stats').fetchone()[0],1)
    def test_duplicate_owner_across_platforms(self):
        self.create()
        with self.assertRaises(rookie_builder.RookieConflict):
            rookie_builder.create_linked_rookie(int(A),'Other','L',SPRITE,STATS)
    def test_duplicate_name_case_insensitive(self):
        self.create()
        with self.assertRaises(rookie_builder.RookieConflict):
            self.create(B,'saint')
    def test_concurrent_creation(self):
        def attempt(name):
            try:self.create(A,name);return True
            except rookie_builder.RookieConflict:return False
        with ThreadPoolExecutor(max_workers=2) as ex:
            self.assertEqual(sum(ex.map(attempt,['One','Two'])),1)
    def test_bad_stats_and_identity(self):
        for stats in ({**STATS,'spin':16},{**STATS,'spin':True},{**STATS,'spin':30,'accuracy':0}):
            with self.assertRaises(ValueError):self.create(stats=stats)
        with self.assertRaises(ValueError):self.create(name='bad\x00name')
        with self.assertRaises(ValueError):self.create(identity='bad')
    def test_creation_switch(self):
        with patch.dict(os.environ,{'BOWLING_WEB_CREATE':'0'}):
            with self.assertRaises(web_account.AccountUnavailable):self.create()
    def test_form_escapes(self):
        page=_rookie_form(UserSession(A,'Saint','csrf',1),{'name':'"><script>'},'<oops>')
        self.assertIn('&lt;script&gt;',page)
        self.assertIn('&lt;oops&gt;',page)
        self.assertNotIn('<script>',page)
