import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from storage import database
from services import web_account,web_friendly,rookie_builder
from services.bowler_sprites import installed_sprites
from services.web_club_ui import _friendly_page
from services.web_oauth import UserSession

A='123456789012345678'
B='234567890123456789'
C='345678901234567890'

class FriendlyTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/'test.db'
        for p in (patch.object(database,'DB_PATH',self.db),
                  patch.object(web_account,'migration_verified',return_value=True),
                  patch.dict(os.environ,{'BOWLING_DATA_READY':'1','BOWLING_WEB_INTERACTIVE':'1','BOWLING_WEB_FRIENDLY':'1'})):
            p.start();self.addCleanup(p.stop)
        database.init_db()
        for identity,name in ((A,'Saint'),(B,'Rival'),(C,'Other')):
            rookie_builder.create_linked_rookie(int(identity),name,'R',installed_sprites()[0],{k:15 for k in rookie_builder.STATS})
    def invite(self):
        return web_friendly.invite(A,'Rival','house',self.db)
    def action(self,who,m,op):
        return web_friendly.action(who,m['match_id'],m['revision'],op,self.db)
    def start(self):
        return self.action(B,self.invite(),'accept')
    def test_invite_privacy_and_permissions(self):
        m=self.invite()
        self.assertEqual(web_friendly.lobby(C,self.db)['matches'],[])
        for who in (A,C):
            with self.assertRaises(web_friendly.ChallengeConflict):self.action(who,m,'accept')
        self.assertTrue(web_friendly.lobby(B,self.db)['matches'][0]['can_accept'])
        self.assertEqual(self.action(B,m,'decline')['status'],'declined')
    def test_turns_and_complete_no_rewards(self):
        m=self.start()
        with self.assertRaises(web_friendly.ChallengeConflict):self.action(B,m,'bowl')
        for _ in range(42):
            if m['status']=='complete':break
            who=A if m['game']['turn']=='Saint' else B
            m=self.action(who,m,'bowl')
        self.assertEqual(m['status'],'complete')
        self.assertEqual(len(m['game']['scores']),2)
        for card in m['game']['scorecards']:
            self.assertEqual(len(card['frames']),10)
            self.assertEqual(card['confirmed_score'],m['game']['scores'][card['name']])
        with sqlite3.connect(self.db) as c:
            for table in ('games','game_history','achievements','career_timeline','bowler_progression','exhibition_rewards','active_sessions'):
                self.assertEqual(c.execute('SELECT count(*) FROM '+table).fetchone()[0],0,table)
            self.assertEqual(c.execute('SELECT sum(games) FROM bowler_stats').fetchone()[0],0)
    def test_concurrent_bowl_and_recovery(self):
        m=self.start()
        def attempt(_):
            try:self.action(A,m,'bowl');return True
            except web_friendly.ChallengeConflict:return False
        with ThreadPoolExecutor(max_workers=2) as ex:
            self.assertEqual(sum(ex.map(attempt,range(2))),1)
        recovered=web_friendly.lobby(A,self.db)['matches'][0]
        self.assertEqual(recovered['game']['delivery_no'],1)
        self.assertEqual(web_friendly.lobby(B,self.db)['matches'][0]['game'],recovered['game'])
        for key in ('rng_state','seed','owner_id','bowler_id','state_json'):
            self.assertNotIn(key,str(recovered))
    def test_abandon_and_stale_revision(self):
        m=self.start()
        ended=self.action(A,m,'abandon')
        self.assertEqual(ended['status'],'abandoned')
        with self.assertRaises(web_friendly.ChallengeConflict):self.action(A,m,'bowl')
    def test_expiration_without_reward(self):
        m=self.invite()
        with sqlite3.connect(self.db) as c:
            c.execute("UPDATE web_friendly_matches SET updated_at=datetime('now','-25 hours')")
        self.assertEqual(web_friendly.lobby(B,self.db)['matches'][0]['status'],'expired')
        with self.assertRaises(web_friendly.ChallengeConflict):self.action(B,m,'accept')
    def test_outgoing_limit_and_kill_switch(self):
        self.invite()
        with self.assertRaises(web_friendly.ChallengeConflict):web_friendly.invite(A,'Other','house',self.db)
        with patch.dict(os.environ,{'BOWLING_WEB_FRIENDLY':'0'}):
            with self.assertRaises(web_account.AccountUnavailable):web_friendly.invite(C,'Rival','house',self.db)
    def test_markup(self):
        self.start()
        page=_friendly_page(web_friendly.lobby(A,self.db),UserSession(A,'Saint','csrf',1))
        self.assertIn('BOWL',page)
        self.assertIn('Saint vs Rival',page)
        self.assertIn('No XP',page)
