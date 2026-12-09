import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch,AsyncMock
from types import SimpleNamespace
from storage import database
from services import web_account,web_friendly,shared_friendly,rookie_builder
from services.bowler_sprites import installed_sprites
from cogs.shared_friendly import FriendlyLobby,lobby_embed,private_defer

A='123456789012345678'
B='234567890123456789'
C='345678901234567890'

class SharedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/'test.db'
        for p in (patch.object(database,'DB_PATH',self.db),
                  patch.object(web_account,'migration_verified',return_value=True),
                  patch.dict(os.environ,{'BOWLING_DATA_READY':'1','BOWLING_WEB_INTERACTIVE':'1','BOWLING_WEB_FRIENDLY':'1','BOWLING_DISCORD_SHARED_FRIENDLY':'1'})):
            p.start();self.addCleanup(p.stop)
        database.init_db()
        for identity,name in ((A,'Saint'),(B,'Rival'),(C,'Other')):
            rookie_builder.create_linked_rookie(int(identity),name,'R',installed_sprites()[0],{k:15 for k in rookie_builder.STATS})
    def start(self):
        m=shared_friendly.invite(int(A),'Rival','house',self.db)
        return web_friendly.action(B,m['match_id'],m['revision'],'accept',self.db)
    def test_cross_platform_complete(self):
        m=self.start()
        for n in range(42):
            if m['status']=='complete':break
            who=A if m['game']['turn']=='Saint' else B
            adapter=shared_friendly if n%2 else web_friendly
            m=adapter.action(who,m['match_id'],m['revision'],'bowl',self.db)
        self.assertEqual(m['status'],'complete')
        self.assertEqual(shared_friendly.lobby(A,self.db)['matches'][0]['game'],web_friendly.lobby(B,self.db)['matches'][0]['game'])
        with sqlite3.connect(self.db) as c:
            for table in ('games','game_history','achievements','career_timeline','bowler_progression','exhibition_rewards','active_sessions'):
                self.assertEqual(c.execute('SELECT count(*) FROM '+table).fetchone()[0],0)
    def test_simultaneous_web_and_discord_bowl(self):
        m=self.start()
        def attempt(adapter):
            try:adapter.action(A,m['match_id'],m['revision'],'bowl',self.db);return True
            except web_friendly.ChallengeConflict:return False
        with ThreadPoolExecutor(max_workers=2) as ex:
            self.assertEqual(sum(ex.map(attempt,[web_friendly,shared_friendly])),1)
        self.assertEqual(shared_friendly.lobby(A,self.db)['matches'][0]['game']['delivery_no'],1)
    def test_participant_permissions(self):
        m=self.start()
        for identity in (B,C):
            with self.assertRaises(web_friendly.ChallengeConflict):
                shared_friendly.action(identity,m['match_id'],m['revision'],'bowl',self.db)
        self.assertEqual(shared_friendly.lobby(C,self.db)['matches'],[])
    def test_opt_in_notifications_once_and_no_match_change(self):
        m=web_friendly.invite(A,'Rival','house',self.db)
        self.assertEqual(shared_friendly.claim_notifications(self.db),[])
        shared_friendly.notification_preference(B,True,self.db)
        self.assertEqual(shared_friendly.claim_notifications(self.db),[{'recipient':int(B),'challenger':'Saint'}])
        self.assertEqual(shared_friendly.claim_notifications(self.db),[])
        self.assertEqual(web_friendly.lobby(B,self.db)['matches'][0]['revision'],m['revision'])
    def test_opt_out_and_disabled_adapter(self):
        shared_friendly.notification_preference(B,True,self.db)
        shared_friendly.notification_preference(B,False,self.db)
        web_friendly.invite(A,'Rival','house',self.db)
        self.assertEqual(shared_friendly.claim_notifications(self.db),[])
        with patch.dict(os.environ,{'BOWLING_DISCORD_SHARED_FRIENDLY':'0'}):
            with self.assertRaises(web_account.AccountUnavailable):shared_friendly.lobby(A,self.db)
            self.assertEqual(len(web_friendly.lobby(A,self.db)['matches']),1)
    def test_no_notification_after_decline(self):
        shared_friendly.notification_preference(B,True,self.db)
        m=web_friendly.invite(A,'Rival','house',self.db)
        shared_friendly.action(B,m['match_id'],m['revision'],'decline',self.db)
        self.assertEqual(shared_friendly.claim_notifications(self.db),[])

class DiscordViewTests(unittest.IsolatedAsyncioTestCase):
    async def test_private_defer_public_panel(self):
        i=SimpleNamespace(message=SimpleNamespace(flags=SimpleNamespace(ephemeral=False)),response=SimpleNamespace(defer=AsyncMock()))
        await private_defer(i)
        i.response.defer.assert_awaited_once_with(ephemeral=True,thinking=True)
    async def test_private_defer_reuses_ephemeral_panel(self):
        i=SimpleNamespace(message=SimpleNamespace(flags=SimpleNamespace(ephemeral=True)),response=SimpleNamespace(defer=AsyncMock()))
        await private_defer(i)
        i.response.defer.assert_awaited_once_with()
    async def test_lobby_owner_and_empty_state(self):
        data={'bowler':'Saint','matches':[]}
        view=FriendlyLobby(int(A),data)
        self.addCleanup(view.stop)
        i=SimpleNamespace(user=SimpleNamespace(id=int(B)),response=SimpleNamespace(send_message=AsyncMock()))
        self.assertFalse(await view.interaction_check(i))
        self.assertTrue(i.response.send_message.call_args.kwargs['ephemeral'])
        self.assertIn('No recent challenges',[field.name for field in lobby_embed(data).fields])
