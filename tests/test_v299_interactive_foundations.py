import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from aiohttp.test_utils import TestClient,TestServer
from services import web_account,web_oauth,public_site
from services.web_club_ui import _spectator

A='123456789012345678'
B='234567890123456789'


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/'test.db'
        with sqlite3.connect(self.db) as c:
            c.execute("CREATE TABLE web_account_preferences(owner_id INTEGER PRIMARY KEY,replay_mode TEXT,revision INTEGER)")
        self.env=patch.dict(os.environ,{'BOWLING_DATA_READY':'1','BOWLING_WEB_INTERACTIVE':'1'})
        self.env.start(); self.addCleanup(self.env.stop)
        p=patch.object(web_account,'migration_verified',return_value=True)
        p.start();self.addCleanup(p.stop)
    def test_default_and_owner_isolation(self):
        self.assertEqual(web_account.preferences(A,self.db),{'replay_mode':'automatic','revision':0})
        self.assertEqual(web_account.save_preferences(A,'manual',0,self.db)['revision'],1)
        self.assertEqual(web_account.preferences(B,self.db)['revision'],0)
    def test_retry_does_not_repeat_write(self):
        first=web_account.save_preferences(A,'manual',0,self.db)
        self.assertEqual(web_account.save_preferences(A,'manual',0,self.db),first)
    def test_stale_different_update_rejected(self):
        web_account.save_preferences(A,'manual',0,self.db)
        with self.assertRaises(web_account.AccountConflict):
            web_account.save_preferences(A,'automatic',0,self.db)
    def test_kill_switch(self):
        with patch.dict(os.environ,{'BOWLING_WEB_INTERACTIVE':'0'}):
            with self.assertRaises(web_account.AccountUnavailable):
                web_account.save_preferences(A,'manual',0,self.db)
    def test_invalid_owner_and_fields(self):
        for owner in ('invalid','9999999999999999999'):
            with self.assertRaises(ValueError):
                web_account.preferences(owner,self.db)
        with self.assertRaises(ValueError):
            web_account.save_preferences(A,'arbitrary',0,self.db)
    def test_manual_preference_disables_initial_autoplay(self):
        self.assertNotIn('type="checkbox" checked',_spectator('x',True,False))

class RouteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.ready=patch.object(public_site,'migration_ready',return_value=True)
        self.ready.start()
        self.env=patch.dict(os.environ,{'BOWLING_WEB_INTERACTIVE':'1'})
        self.env.start()
        self.app=public_site.create_public_app(None)
        self.client=TestClient(TestServer(self.app))
        await self.client.start_server()
        self.key,self.session=self.app['club_oauth'].new_session({'id':A,'username':'Saint'})
        self.headers={'Cookie':web_oauth.COOKIE_NAME+'='+self.key}
    async def asyncTearDown(self):
        await self.client.close()
        self.env.stop();self.ready.stop()
    async def test_unauthenticated_routes(self):
        r=await self.client.get('/api/v1/me/settings')
        self.assertEqual(r.status,401)
        r=await self.client.post('/club/play/settings',data={'replay_mode':'manual'})
        self.assertEqual(r.status,401)
    async def test_csrf_and_owner_injection(self):
        for fields,status in [({'csrf':'wrong','replay_mode':'manual','revision':'0'},403),
                              ({'csrf':self.session.csrf,'replay_mode':'manual','revision':'0','owner_id':B},400)]:
            r=await self.client.post('/club/play/settings',data=fields,headers=self.headers)
            self.assertEqual(r.status,status)
    async def test_authenticated_save_uses_session_identity(self):
        with patch.object(web_account,'save_preferences',return_value={'revision':1,'replay_mode':'manual'}) as save:
            r=await self.client.post('/club/play/settings',data={'csrf':self.session.csrf,'replay_mode':'manual','revision':'0'},headers=self.headers,allow_redirects=False)
            self.assertEqual(r.status,303)
            save.assert_called_once_with(A,'manual',0)
            self.assertEqual(r.headers['Cache-Control'],'no-store')
