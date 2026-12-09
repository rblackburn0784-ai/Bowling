import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from storage import database
from services import web_account,web_locker,rookie_builder
from services.v271 import set_bowler_ball,bowler_loadout
from services.roster import get_bowler_by_owner
from services.web_club_ui import _locker_page
from services.web_oauth import UserSession
from services.bowler_sprites import installed_sprites

A='123456789012345678'
B='234567890123456789'

class LockerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/'test.db'
        for p in (patch.object(database,'DB_PATH',self.db),
                  patch.object(web_account,'migration_verified',return_value=True),
                  patch.dict(os.environ,{'BOWLING_DATA_READY':'1','BOWLING_WEB_INTERACTIVE':'1','BOWLING_WEB_LOCKER':'1'})):
            p.start();self.addCleanup(p.stop)
        database.init_db()
        self.keys=installed_sprites()
        self.bid=rookie_builder.create_linked_rookie(int(A),'Saint','R',self.keys[0],{k:15 for k in rookie_builder.STATS})
    def test_default_and_owner_isolation(self):
        self.assertEqual(web_locker.state(A,self.db)['ball'],'hybrid')
        self.assertIsNone(web_locker.state(B,self.db))
        with self.assertRaises(web_locker.LockerConflict):
            web_locker.save(B,'ball','solid','hybrid',self.db)
    def test_ball_round_trip(self):
        web_locker.save(A,'ball','solid','hybrid',self.db)
        self.assertEqual(bowler_loadout(self.bid)['primary_ball'],'solid')
        set_bowler_ball(self.bid,'pearl')
        self.assertEqual(web_locker.state(A,self.db)['ball'],'pearl')
    def test_character_round_trip_and_stats_unchanged(self):
        before=get_bowler_by_owner(int(A))
        web_locker.save(A,'sprite',self.keys[1],self.keys[0],self.db)
        after=get_bowler_by_owner(int(A))
        self.assertEqual(after.sprite_key,self.keys[1])
        self.assertEqual(before.stat_total,after.stat_total)
        self.assertEqual(before.rank,after.rank)
    def test_stale_discord_change_rejected(self):
        set_bowler_ball(self.bid,'pearl')
        with self.assertRaises(web_locker.LockerConflict):
            web_locker.save(A,'ball','solid','hybrid',self.db)
    def test_repeated_save_and_invalid_fields(self):
        first=web_locker.save(A,'ball','solid','hybrid',self.db)
        self.assertEqual(first,web_locker.save(A,'ball','solid','hybrid',self.db))
        for kind,choice in [('ball','bogus'),('sprite','../secret'),('rank','50')]:
            with self.assertRaises(ValueError):web_locker.save(A,kind,choice,'',self.db)
    def test_switch_and_read_only(self):
        with patch.dict(os.environ,{'BOWLING_WEB_LOCKER':'0'}):
            self.assertEqual(web_locker.state(A,self.db)['ball'],'hybrid')
            with self.assertRaises(web_account.AccountUnavailable):
                web_locker.save(A,'ball','solid','hybrid',self.db)
    def test_catalog_and_escaped_markup(self):
        catalog=web_locker.catalog('Saint')
        self.assertEqual(len(catalog['balls']),5)
        self.assertEqual(catalog['spare_ball'],'plastic')
        page=_locker_page(UserSession(A,'Saint','csrf',1),{'name':'<Saint>','sprite':self.keys[0],'ball':'hybrid'},True)
        self.assertIn('&lt;Saint&gt;',page)
        self.assertIn('Automatic spare ball',page)
        self.assertNotIn('<Saint>',page)
