import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from storage import database
from services import web_account,web_practice,rookie_builder
from services.bowler_sprites import installed_sprites
from services.web_club_ui import _practice_page
from services.web_oauth import UserSession

A='123456789012345678'
B='234567890123456789'

class PracticeTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/'test.db'
        for p in (patch.object(database,'DB_PATH',self.db),
                  patch.object(web_account,'migration_verified',return_value=True),
                  patch.dict(os.environ,{'BOWLING_DATA_READY':'1','BOWLING_WEB_INTERACTIVE':'1','BOWLING_WEB_PRACTICE':'1'})):
            p.start();self.addCleanup(p.stop)
        database.init_db()
        self.bid=rookie_builder.create_linked_rookie(int(A),'Saint','R',installed_sprites()[0],{k:15 for k in rookie_builder.STATS})
    def action(self,op,rev,lane=None,ball=None,owner=A):
        return web_practice.action(owner,op,rev,lane,ball,self.db)
    def start(self):
        return self.action('start','','house','hybrid')
    def test_complete_game_no_rewards(self):
        d=self.start()
        for i in range(21):
            if d['game']['complete']:break
            d=self.action('bowl',d['revision'])
        self.assertTrue(d['game']['complete'])
        self.assertEqual(len(d['game']['scorecard']['frames']),10)
        self.assertEqual(d['game']['score'],d['game']['scorecard']['confirmed_score'])
        self.assertTrue(0<=d['game']['score']<=300)
        with sqlite3.connect(self.db) as c:
            for table in ('games','game_history','achievements','career_timeline','bowler_progression','exhibition_rewards','active_sessions'):
                self.assertEqual(c.execute('SELECT count(*) FROM '+table).fetchone()[0],0,table)
            self.assertEqual(c.execute('SELECT games FROM bowler_stats WHERE bowler_id=?',(self.bid,)).fetchone()[0],0)
        with self.assertRaises(web_practice.PracticeConflict):self.action('bowl',d['revision'])
    def test_duplicate_and_concurrent_throw(self):
        d=self.start()
        def attempt(_):
            try:self.action('bowl',d['revision']);return True
            except web_practice.PracticeConflict:return False
        with ThreadPoolExecutor(max_workers=2) as ex:
            self.assertEqual(sum(ex.map(attempt,range(2))),1)
        self.assertEqual(web_practice.state(A,self.db)['game']['delivery_no'],1)
    def test_resume_and_abandon_stale_token(self):
        d=self.start(); d=self.action('bowl',d['revision'])
        self.assertEqual(web_practice.state(A,self.db),d)
        cleared=self.action('abandon',d['revision'])
        self.assertIsNone(cleared['game'])
        with self.assertRaises(web_practice.PracticeConflict):self.action('bowl',d['revision'])
        self.assertIsNotNone(self.action('start',cleared['revision'],'dry','solid')['game'])
    def test_owner_isolation_and_no_seed_exposure(self):
        d=self.start()
        self.assertIsNone(web_practice.state(B,self.db)['game'])
        with self.assertRaises(web_practice.PracticeConflict):self.action('bowl',d['revision'],owner=B)
        for key in ('rng_state','seed','owner_id','bowler_id','state_json'):
            self.assertNotIn(key,str(d))
    def test_invalid_lane_ball_and_switch(self):
        for lane,ball in [('bad','hybrid'),('house','bad')]:
            with self.assertRaises(ValueError):self.action('start','',lane,ball)
        with patch.dict(os.environ,{'BOWLING_WEB_PRACTICE':'0'}):
            with self.assertRaises(web_account.AccountUnavailable):self.start()
    def test_no_reset_of_active_game_without_abandon(self):
        d=self.start()
        with self.assertRaises(web_practice.PracticeConflict):self.action('start',d['revision'],'dry','solid')
    def test_markup(self):
        d=self.start()
        page=_practice_page(d,UserSession(A,'Saint','csrf',1))
        self.assertIn('BOWL',page)
        self.assertIn('No XP',page)
        self.assertIn('data-pin=',page)
