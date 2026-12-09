import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
from storage import database
from services import standalone_accounts as a,web_account,web_oauth,rookie_builder,web_friendly,web_practice,web_club
from services.bowler_sprites import installed_sprites

ADMIN='123456789012345678'
OTHER='234567890123456789'
PASSWORD='long-test-password-123'

class StandaloneTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/'test.db'
        for p in (patch.object(database,'DB_PATH',self.db),patch.object(web_account,'DB_PATH',self.db),
                  patch.object(web_club,'DB_PATH',self.db),patch.object(web_club,'migration_verified',return_value=True),
                  patch.object(web_account,'migration_verified',return_value=True),
                  patch.dict(os.environ,{'BOWLING_DATA_READY':'1','BOWLING_WEB_INTERACTIVE':'1','BOWLING_STANDALONE_ACCOUNTS':'1','BOWLING_ACCOUNT_ADMINS':ADMIN,'BOWLING_WEB_CREATE':'1','BOWLING_WEB_FRIENDLY':'1','BOWLING_WEB_PRACTICE':'1'})):
            p.start();self.addCleanup(p.stop)
        a.ATTEMPTS.clear()
        database.init_db()
    def activate(self,player='saint'):
        token=a.issue(ADMIN,player,database=self.db)
        a.redeem(token,PASSWORD,self.db)
        return a.login(player,PASSWORD,self.db)
    def test_one_use_and_hash_only(self):
        token=a.issue(ADMIN,'saint',database=self.db)
        a.redeem(token,PASSWORD,self.db)
        with self.assertRaises(a.AuthFailure):a.redeem(token,PASSWORD,self.db)
        with self.assertRaises(a.AuthFailure):a.issue(ADMIN,'SAINT',database=self.db)
        with sqlite3.connect(self.db) as c:
            self.assertNotIn(PASSWORD,str(c.execute('SELECT * FROM standalone_accounts').fetchall()))
            self.assertEqual(c.execute('SELECT count(*) FROM standalone_links').fetchone()[0],0)
        owner,player,epoch=a.login('SAINT',PASSWORD,self.db)
        self.assertLess(owner,0)
        self.assertTrue(a.session_valid(str(owner),epoch,self.db))
    def test_reset_revokes_and_preserves_owner(self):
        owner,_,epoch=self.activate()
        token=a.issue(ADMIN,'saint',True,self.db)
        self.assertFalse(a.session_valid(str(owner),epoch,self.db))
        with self.assertRaises(a.AuthFailure):a.login('saint',PASSWORD,self.db)
        a.redeem(token,'another-long-password',self.db)
        new_owner,_,new_epoch=a.login('saint','another-long-password',self.db)
        self.assertEqual(owner,new_owner)
        self.assertGreater(new_epoch,epoch)
    def test_admin_and_expiry(self):
        with self.assertRaises(a.AuthFailure):a.issue(OTHER,'saint',database=self.db)
        token=a.issue(ADMIN,'saint',database=self.db)
        with sqlite3.connect(self.db) as c:c.execute('UPDATE standalone_links SET expires_at=0')
        with self.assertRaises(a.AuthFailure):a.redeem(token,PASSWORD,self.db)
    def test_concurrent_redemption(self):
        token=a.issue(ADMIN,'saint',database=self.db)
        def attempt(_):
            try:a.redeem(token,PASSWORD,self.db);return True
            except (a.AuthFailure,a.AuthBusy):return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sum(pool.map(attempt,range(2))),1)
    def test_shared_bowler_practice_and_discord_friendly(self):
        owner,player,epoch=self.activate()
        identity=str(owner)
        stats={k:15 for k in rookie_builder.STATS}
        sprite=installed_sprites()[0]
        rookie_builder.create_web_rookie(identity,'Saint','R',sprite,stats,self.db)
        rookie_builder.create_linked_rookie(int(OTHER),'Rival','R',sprite,stats)
        self.assertEqual(web_club.personal_dashboard(identity)['bowler']['name'],'Saint')
        with self.assertRaises(rookie_builder.RookieConflict):rookie_builder.create_web_rookie(identity,'Duplicate','R',sprite,stats,self.db)
        p=web_practice.action(identity,'start','','house','hybrid',self.db)
        self.assertEqual(web_practice.action(identity,'bowl',p['revision'],database=self.db)['game']['delivery_no'],1)
        m=web_friendly.invite(OTHER,'Saint','house',self.db)
        self.assertEqual(web_friendly.action(identity,m['match_id'],m['revision'],'accept',self.db)['status'],'active')
        manager=web_oauth.OAuthManager()
        _,session=manager.new_local_session(owner,player,epoch)
        self.assertEqual(session.discord_id,identity)
        self.assertEqual(session.local_epoch,epoch)
    def test_backup_recovery(self):
        owner,_,epoch=self.activate()
        backup=Path(self.tmp.name)/'backup.db'
        with sqlite3.connect(self.db) as source,sqlite3.connect(backup) as dest:
            source.backup(dest)
            self.assertEqual(dest.execute('PRAGMA quick_check').fetchone()[0],'ok')
        self.assertTrue(a.session_valid(str(owner),epoch,backup))
        self.assertEqual(a.login('saint',PASSWORD,backup)[0],owner)
    def test_disable_invalidates_local_session(self):
        owner,_,epoch=self.activate()
        with patch.dict(os.environ,{'BOWLING_STANDALONE_ACCOUNTS':'0'}):
            self.assertFalse(a.session_valid(str(owner),epoch,self.db))
