import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from storage import database
from services import web_account,web_competitions as wc,rookie_builder,league_engine
from services.bowler_sprites import installed_sprites
from services.web_club_ui import _competition_centre
from services.web_oauth import UserSession

A='123456789012345678'
B='234567890123456789'
C='345678901234567890'

class CompetitionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/'test.db'
        for p in (patch.object(database,'DB_PATH',self.db),
                  patch.object(web_account,'migration_verified',return_value=True),
                  patch.dict(os.environ,{'BOWLING_DATA_READY':'1','BOWLING_WEB_INTERACTIVE':'1','BOWLING_WEB_COMPETITIONS':'1','BOWLING_WEB_COMPETITION_ADMINS':C})):
            p.start();self.addCleanup(p.stop)
        database.init_db()
        self.ids={}
        for identity,name in ((A,'Saint'),(B,'Rival'),(C,'Other')):
            self.ids[identity]=rookie_builder.create_linked_rookie(int(identity),name,'R',installed_sprites()[0],{k:15 for k in rookie_builder.STATS})
    def act(self,who,op,**fields):
        return wc.action(who,op,fields,self.db)
    def view(self,who):
        return wc.dashboard(who,self.db)
    def team(self):
        self.act(A,'create',name='Saints')
        return self.view(A)['teams'][0]['id']
    def competition(self,entrant='individual'):
        cid=league_engine.create_competition('Cup',entrant_type=entrant)
        self.assertTrue(league_engine.transition(cid,'registration')[0])
        return str(cid)
    def test_consent_and_owner_permissions(self):
        tid=self.team()
        with self.assertRaises(wc.CompetitionConflict):self.act(B,'invite',team=tid,name='Other')
        self.act(A,'invite',team=tid,name='Rival')
        self.assertEqual(len(self.view(A)['teams'][0]['roster']),1)
        token=self.view(B)['invites'][0]['token']
        with self.assertRaises(wc.CompetitionConflict):self.act(C,'accept',token=token)
        self.act(B,'accept',token=token)
        self.assertEqual(len(self.view(A)['teams'][0]['roster']),2)
        self.act(B,'leave',team=tid)
        self.assertEqual(len(self.view(A)['teams'][0]['roster']),1)
    def test_registration_is_explicit_and_owner_scoped(self):
        cid=self.competition()
        with self.assertRaises(wc.CompetitionConflict):self.act(A,'registration',competition=cid,open='1')
        with self.assertRaises(wc.CompetitionConflict):self.act(A,'register',competition=cid,entrant=str(self.ids[A]))
        self.act(C,'registration',competition=cid,open='1')
        with self.assertRaises(wc.CompetitionConflict):self.act(A,'register',competition=cid,entrant=str(self.ids[B]))
        self.act(A,'register',competition=cid,entrant=str(self.ids[A]))
        league_engine.register(int(cid),self.ids[A],seed=7)
        self.act(A,'register',competition=cid,entrant=str(self.ids[A]))
        with sqlite3.connect(self.db) as c:
            self.assertEqual(c.execute('SELECT seed FROM competition_entries').fetchone()[0],7)
    def test_team_registration_protects_roster(self):
        tid=self.team()
        cid=self.competition('team')
        self.act(C,'registration',competition=cid,open='1')
        self.act(A,'register',competition=cid,entrant=tid)
        with self.assertRaises(wc.CompetitionConflict):self.act(A,'invite',team=tid,name='Rival')
        self.assertTrue(self.view(A)['teams'][0]['locked'])
    def test_no_score_submission(self):
        with self.assertRaises(ValueError):self.act(C,'report',score='300')
    def test_read_only_and_markup(self):
        self.team()
        with patch.dict(os.environ,{'BOWLING_WEB_COMPETITIONS':'0'}):
            d=self.view(A)
            with self.assertRaises(web_account.AccountUnavailable):self.act(A,'create',name='More')
            page=_competition_centre(d,UserSession(A,'Saint','csrf',1))
            self.assertIn('Saints',page)
            self.assertNotIn('method="post"',page)
