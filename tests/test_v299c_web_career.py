import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from storage import database
from services import web_account,web_career,rookie_builder
from services.web_club_ui import _career_page
from services.bowler_sprites import installed_sprites

A='123456789012345678'
B='234567890123456789'

class CareerDashboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/'test.db'
        for p in (patch.object(database,'DB_PATH',self.db),
                  patch.object(web_account,'migration_verified',return_value=True),
                  patch.dict(os.environ,{'BOWLING_DATA_READY':'1'})):
            p.start();self.addCleanup(p.stop)
        database.init_db()
        self.bid=rookie_builder.create_linked_rookie(int(A),'<Saint>','R',installed_sprites()[0],{k:15 for k in rookie_builder.STATS})
    def test_empty_rookie_and_other_owner(self):
        d=web_career.dashboard(A,self.db)
        self.assertEqual(d['rank'],1)
        self.assertEqual(d['rank_title'],'Rookie')
        self.assertIsNone(d['average'])
        self.assertEqual(d['recent'],[])
        self.assertIsNone(web_career.dashboard(B,self.db))
    def test_committed_scores_and_milestones(self):
        with sqlite3.connect(self.db) as c:
            c.execute('UPDATE bowler_stats SET games=2,total_pins=420,high_game=240,strikes=22 WHERE bowler_id=?',(self.bid,))
            for score in (180,240):
                c.execute('INSERT INTO game_history(bowler_id,score) VALUES(?,?)',(self.bid,score))
            c.execute("INSERT INTO achievements(bowler_id,code,title) VALUES(?,'debut','League Debut')",(self.bid,))
        d=web_career.dashboard(A,self.db)
        self.assertEqual(d['average'],210)
        self.assertEqual([r['score'] for r in d['recent']],[180,240])
        self.assertEqual(d['recent_average'],210)
        self.assertTrue(d['milestones'][0]['earned'])
        self.assertEqual(d['achievement_count'],1)
    def test_no_private_identifiers(self):
        d=web_career.dashboard(A,self.db)
        self.assertNotIn('owner_id',str(d))
        self.assertNotIn('bowler_id',str(d))
    def test_html_escape_and_empty_history(self):
        html=_career_page(web_career.dashboard(A,self.db))
        self.assertIn('&lt;Saint&gt;',html)
        self.assertNotIn('<Saint>',html)
        self.assertIn('No ranked games',html)
    def test_read_only_when_web_writes_disabled(self):
        with patch.dict(os.environ,{'BOWLING_WEB_INTERACTIVE':'0'}):
            self.assertEqual(web_career.dashboard(A,self.db)['rank'],1)
    def test_no_unverified_data(self):
        with patch.dict(os.environ,{'BOWLING_DATA_READY':'0'}):
            with self.assertRaises(web_account.AccountUnavailable):web_career.dashboard(A,self.db)
