import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from concurrent.futures import ThreadPoolExecutor
from services import standalone_accounts as a,web_account,web_oauth,rookie_builder,scheduled_backups as backups
from services.bowler_sprites import installed_sprites
from services.fresh_start import bootstrap
from storage import database

ADMIN='123456789012345678'
DISCORD='234567890123456789'
OTHER='345678901234567890'
PASSWORD='long-test-password-123'

class AcceptanceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/'gutter_saints.db'
        for p in (patch.object(database,'DB_PATH',self.db),patch.object(web_account,'DB_PATH',self.db),
                  patch.object(web_account,'migration_verified',return_value=True),
                  patch.dict(os.environ,{'BOWLING_DATA_READY':'1','BOWLING_WEB_INTERACTIVE':'1','BOWLING_STANDALONE_ACCOUNTS':'1','BOWLING_ACCOUNT_ADMINS':ADMIN,'BOWLING_WEB_CREATE':'1'})):
            p.start();self.addCleanup(p.stop)
        a.ATTEMPTS.clear()
        database.init_db()
    def activate(self,player='saint'):
        t=a.issue(ADMIN,player,database=self.db)
        a.redeem(t,PASSWORD,self.db)
        return a.login(player,PASSWORD,self.db)
    def rookie(self,owner,name):
        return rookie_builder.create_web_rookie(str(owner),name,'R',installed_sprites()[0],{k:15 for k in rookie_builder.STATS},self.db)
    def test_link_existing_discord_career_no_duplicate(self):
        owner,_,epoch=self.activate()
        bid=self.rookie(DISCORD,'Saint')
        self.assertEqual(a.link_discord(str(owner),epoch,DISCORD,self.db),int(DISCORD))
        self.assertFalse(a.session_valid(str(owner),epoch,self.db))
        linked,_,new_epoch=a.login('saint',PASSWORD,self.db)
        self.assertEqual(linked,int(DISCORD))
        self.assertTrue(a.session_valid(str(linked),new_epoch,self.db))
        with self.assertRaises(rookie_builder.RookieConflict):self.rookie(owner,'Old session')
        with self.assertRaises(rookie_builder.RookieConflict):self.rookie(linked,'Duplicate')
        with sqlite3.connect(self.db) as c:
            self.assertEqual(c.execute('SELECT id,owner_id FROM bowlers').fetchall(),[(bid,int(DISCORD))])
    def test_no_merge_and_admin_link(self):
        owner,_,epoch=self.activate()
        with self.assertRaises(a.AuthFailure):a.link_discord(str(owner),epoch,ADMIN,self.db)
        self.rookie(owner,'Saint')
        with self.assertRaises(a.AuthFailure):a.link_discord(str(owner),epoch,DISCORD,self.db)
    def test_link_races_rookie_creation(self):
        owner,_,epoch=self.activate()
        def link():
            try:a.link_discord(str(owner),epoch,DISCORD,self.db);return True
            except a.AuthFailure:return False
        def create():
            try:self.rookie(owner,'Saint');return True
            except rookie_builder.RookieConflict:return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            jobs=[pool.submit(link),pool.submit(create)]
            self.assertEqual(sum(j.result() for j in jobs),1)
    def test_linked_reset_requires_discord_owner(self):
        owner,_,epoch=self.activate()
        a.link_discord(str(owner),epoch,DISCORD,self.db)
        _,_,linked_epoch=a.login('saint',PASSWORD,self.db)
        with self.assertRaises(a.AuthFailure):a.issue(ADMIN,'saint',True,self.db)
        with self.assertRaises(a.AuthFailure):a.linked_reset(OTHER,self.db)
        token=a.linked_reset(DISCORD,self.db)
        self.assertFalse(a.session_valid(DISCORD,linked_epoch,self.db))
        a.redeem(token,'another-password-123',self.db)
        self.assertEqual(a.login('saint','another-password-123',self.db)[0],int(DISCORD))
    def test_epoch_rechecked_inside_write_transaction(self):
        owner,_,epoch=self.activate()
        a.issue(ADMIN,'saint',True,self.db)
        context=web_account.local_write_identity.set((str(owner),epoch))
        try:
            with self.assertRaises(web_account.AccountUnavailable):
                web_account.save_preferences(str(owner),'manual',0,self.db)
        finally:web_account.local_write_identity.reset(context)
    def test_invite_revocation_and_status(self):
        token=a.issue(ADMIN,'saint',database=self.db)
        self.assertEqual(a.admin_accounts(ADMIN,self.db)[0]['status'],'Invitation pending')
        a.revoke_invitation(ADMIN,'saint',self.db)
        with self.assertRaises(a.AuthFailure):a.redeem(token,PASSWORD,self.db)
        self.assertEqual(a.admin_accounts(ADMIN,self.db)[0]['status'],'Inactive')
    def test_oauth_state_bound_and_unicode_safe(self):
        manager=web_oauth.OAuthManager()
        from urllib.parse import urlsplit,parse_qs
        url,verifier=manager.begin({'client_id':DISCORD,'redirect':'https://example.com/auth/discord/callback'},link_session='session')
        state=parse_qs(urlsplit(url).query)['state'][0]
        with self.assertRaises(web_oauth.OAuthFailure):manager.take_state(state,'☃')
        self.assertEqual(manager.take_state(state,verifier),'session')
        with self.assertRaises(web_oauth.OAuthFailure):manager.take_state(state,verifier)
        with self.assertRaises(web_oauth.OAuthFailure):manager.new_session({'id':'9999999999999999999999'})
    def test_backup_verify_and_corruption(self):
        target=Path(self.tmp.name)/'fresh'/'gutter_saints.db'
        with patch.dict(os.environ,{'BOWLING_FRESH_START':'1','BOWLING_DATA_READY':'0','RAILWAY_RUN_BOT':'0'}):
            bootstrap(target)
        root=Path(self.tmp.name)/'private'
        self.assertTrue(backups.snapshot(target,root,'2026-12-09'))
        self.assertTrue(backups.verify(root/'2026-12-09'))
        self.assertFalse(backups.snapshot(target,root,'2026-12-09'))
        with open(root/'2026-12-09'/'gutter_saints.db','ab') as f:f.write(b'corrupt')
        self.assertFalse(backups.verify(root/'2026-12-09'))
