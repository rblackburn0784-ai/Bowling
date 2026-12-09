"""v2.9.8 — Connected Bowling Club authentication, views and read-only checks."""
import asyncio
import json
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from urllib.parse import parse_qs, urlsplit

from aiohttp.test_utils import TestClient, TestServer
from services import web_oauth, web_club, public_site

USER_A = '123456789012345678'
USER_B = '987654321098765432'
AUTH = {
    'client_id': '112233445566778899',
    'client_secret': 'private-fake-secret',
    'redirect': 'https://gutter-saints-bowling-production.up.railway.app/auth/discord/callback',
}


class OAuthSecurity(unittest.TestCase):
    def setUp(self):
        self.clock = [1000]
        self.oauth = web_oauth.OAuthManager(now=lambda:self.clock[0])

    def test_disabled_until_credentials_present_and_https_uri_is_valid(self):
        with patch.dict(os.environ, {
            'DISCORD_OAUTH_CLIENT_ID':'',
            'DISCORD_OAUTH_CLIENT_SECRET':'',
            'DISCORD_OAUTH_REDIRECT_URI':'',
        }):
            self.assertIsNone(web_oauth.settings())
        with patch.dict(os.environ, {
            'DISCORD_OAUTH_CLIENT_ID':AUTH['client_id'],
            'DISCORD_OAUTH_CLIENT_SECRET':AUTH['client_secret'],
            'DISCORD_OAUTH_REDIRECT_URI':'http://evil.com/auth/discord/callback',
        }):
            self.assertIsNone(web_oauth.settings())
        with patch.dict(os.environ, {
            'DISCORD_OAUTH_CLIENT_ID':AUTH['client_id'],
            'DISCORD_OAUTH_CLIENT_SECRET':AUTH['client_secret'],
            'DISCORD_OAUTH_REDIRECT_URI':AUTH['redirect'],
        }):
            self.assertEqual(web_oauth.settings(), AUTH)

    def test_authorisation_uses_identify_only_and_configured_redirect(self):
        url, verifier = self.oauth.begin(AUTH)
        parsed = urlsplit(url)
        query = parse_qs(parsed.query)
        self.assertEqual(parsed.netloc, 'discord.com')
        self.assertEqual(query['scope'],['identify'])
        self.assertEqual(query['response_type'],['code'])
        self.assertEqual(query['redirect_uri'],[AUTH['redirect']])
        self.assertNotIn('client_secret', parsed.query)
        self.oauth.take_state(query['state'][0], verifier)

    def test_oauth_state_is_single_use_and_bound_to_cookie(self):
        url, verifier = self.oauth.begin(AUTH)
        state = parse_qs(urlsplit(url).query)['state'][0]
        with self.assertRaises(web_oauth.OAuthFailure):
            self.oauth.take_state(state, 'wrong-client-verifier')
        self.oauth.take_state(state, verifier)
        with self.assertRaises(web_oauth.OAuthFailure):
            self.oauth.take_state(state, verifier)

    def test_oauth_state_expires(self):
        url, verifier = self.oauth.begin(AUTH)
        self.clock[0] += web_oauth.STATE_TTL + 1
        with self.assertRaises(web_oauth.OAuthFailure):
            self.oauth.take_state(parse_qs(urlsplit(url).query)['state'][0], verifier)

    def test_server_session_does_not_trust_browser_user_id(self):
        key, data = self.oauth.new_session({'id':USER_A,'username':'Person <A>'})
        self.assertEqual(self.oauth.identify_session(key).discord_id, USER_A)
        self.assertNotIn(USER_B,key)
        self.assertIsNone(self.oauth.identify_session(USER_B))
        with self.assertRaises(web_oauth.OAuthFailure):
            self.oauth.new_session({'id':'not-a-discord-id','username':'bad'})

    def test_logout_requires_correct_csrf(self):
        key, session = self.oauth.new_session({'id':USER_A,'username':'Member'})
        self.assertFalse(self.oauth.logout(key,'forged'))
        self.assertIsNotNone(self.oauth.identify_session(key))
        self.assertTrue(self.oauth.logout(key,session.csrf))
        self.assertIsNone(self.oauth.identify_session(key))

    def test_session_expires_after_ttl(self):
        key,_ = self.oauth.new_session({'id':USER_A})
        self.clock[0] += web_oauth.SESSION_TTL + 1
        self.assertIsNone(self.oauth.identify_session(key))

    def test_pending_state_has_bounded_capacity(self):
        with patch.object(web_oauth,'MAX_SESSIONS',2):
            self.oauth.begin(AUTH)
            self.oauth.begin(AUTH)
            with self.assertRaises(web_oauth.OAuthUnavailable):
                self.oauth.begin(AUTH)


class ClubDataQueries(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name)/'test_bowling.db'
        self.old_db = web_club.DB_PATH
        web_club.DB_PATH = self.path
        self.addCleanup(lambda: setattr(web_club,'DB_PATH',self.old_db))
        self.flag = patch.dict(os.environ,{'BOWLING_DATA_READY':'1'})
        self.flag.start()
        self.addCleanup(self.flag.stop)
        self.verified = patch.object(web_club,'migration_verified',return_value=True)
        self.verified.start()
        self.addCleanup(self.verified.stop)
        # A small fixture with the exact production columns these queries read.
        with sqlite3.connect(self.path) as db:
            db.executescript("""
                CREATE TABLE bowlers(id INTEGER PRIMARY KEY,owner_id INTEGER,name TEXT,
                  rank INTEGER,handedness TEXT,accuracy INTEGER,style INTEGER,flair INTEGER,
                  consistency INTEGER,spin INTEGER,nerves INTEGER,sprite_key TEXT);
                CREATE TABLE bowler_stats(bowler_id INTEGER,games INTEGER,total_pins INTEGER,
                  high_game INTEGER,strikes INTEGER,spares INTEGER,splits INTEGER,
                  split_conversions INTEGER,turkeys INTEGER,clean_games INTEGER,perfect_games INTEGER);
                CREATE TABLE bowler_progression(bowler_id INTEGER,xp INTEGER,credits INTEGER,spent INTEGER);
                CREATE TABLE game_history(id INTEGER PRIMARY KEY,bowler_id INTEGER,score INTEGER,
                  strikes INTEGER,spares INTEGER,clean INTEGER,created_at TEXT);
                CREATE TABLE career_honours(id INTEGER PRIMARY KEY,bowler_id INTEGER,title TEXT,detail TEXT,created_at TEXT);
                CREATE TABLE achievements(bowler_id INTEGER,title TEXT,detail TEXT,earned_at TEXT);
                CREATE TABLE teams(id INTEGER PRIMARY KEY,name TEXT);
                CREATE TABLE team_members(team_id INTEGER,bowler_id INTEGER);
                CREATE TABLE seasons(id INTEGER PRIMARY KEY,name TEXT,status TEXT);
                CREATE TABLE competitions(id INTEGER PRIMARY KEY,name TEXT,kind TEXT,state TEXT,entrant_type TEXT,season_id INTEGER);
                CREATE TABLE competition_standings(competition_id INTEGER,entrant_id INTEGER,
                  played INTEGER,wins INTEGER,draws INTEGER,losses INTEGER,points INTEGER,
                  pins_for INTEGER,pins_against INTEGER);
                CREATE TABLE tournaments(id INTEGER PRIMARY KEY,name TEXT,status TEXT,format TEXT);
                CREATE TABLE active_sessions(channel_id INTEGER,state_json TEXT,updated_at TEXT);
            """)
            db.execute('INSERT INTO bowlers VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                       (1,int(USER_A),'Saint <script>',10,'R',20,21,22,23,24,25,'01_cardigan_classic'))
            db.execute('INSERT INTO bowlers VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
                       (2,int(USER_B),'Other Bowler',8,'L',12,13,14,15,16,17,'02_purple_showman'))
            db.execute('INSERT INTO bowler_stats VALUES (1,4,720,230,12,9,0,0,2,1,0)')
            db.execute('INSERT INTO bowler_progression VALUES (1,120,14,3)')
            db.execute("INSERT INTO game_history VALUES (1,1,230,5,3,0,'2026-12-08')")
            db.execute("INSERT INTO career_honours VALUES (1,1,'Cup Champion','1st','2026-11-19')")
            db.execute("INSERT INTO achievements VALUES (1,'Turkey','3 strikes','2026-11-15')")
            db.execute("INSERT INTO teams VALUES (11,'The Saints')")
            db.execute('INSERT INTO team_members VALUES (11,1)')
            db.execute("INSERT INTO seasons VALUES (1,'Winter League','active')")
            db.execute("INSERT INTO competitions VALUES (2,'Chicago Cup','league','active','team',1)")
            db.execute('INSERT INTO competition_standings VALUES (2,11,3,2,1,0,7,600,500)')
            db.execute("INSERT INTO tournaments VALUES (1,'Neon Cup','registration','single_elimination')")
            public={'competition_id':2,'turn':0,'lane':'house',
                    'players':[{'bowler':{'name':'Saint','owner_id':int(USER_A)},
                                'frame':6}], 'rng_state':'NEVER_REVEAL'}
            private={'friendly_challenge':True,'competition_id':2,'turn':0,
                     'players':[{'bowler':{'name':'Private Challenge'},'frame':3}]}
            db.execute("INSERT INTO active_sessions VALUES (?,?,datetime('now'))",
                       (12,json.dumps(public)))
            db.execute("INSERT INTO active_sessions VALUES (?,?,datetime('now'))",
                       (13,json.dumps(private)))

    def test_private_profile_is_owner_scoped_and_sanitised(self):
        value = web_club.personal_dashboard(USER_A)
        self.assertEqual(value['bowler']['name'],'Saint <script>')
        self.assertEqual(value['statistics']['high_game'],230)
        self.assertEqual(value['progress']['xp'],120)
        self.assertEqual(value['recent'][0]['score'],230)
        self.assertEqual(value['teams'],['The Saints'])
        self.assertEqual(len(value['honours']),1)
        self.assertNotIn('owner_id',json.dumps(value))
        self.assertNotIn('rng_state',json.dumps(value))
        other = web_club.personal_dashboard(USER_B)
        self.assertEqual(other['bowler']['name'],'Other Bowler')
        self.assertIsNone(other['statistics'])
        self.assertNotIn('Saint <script>',json.dumps(other))
        self.assertIsNone(web_club.personal_dashboard('1 OR TRUE'))

    def test_public_competitions_return_only_published_standings(self):
        data=web_club.competition_dashboard()
        self.assertEqual(data['competitions'][0]['name'],'Chicago Cup')
        self.assertEqual(data['competitions'][0]['standings'][0]['points'],7)
        self.assertEqual(data['tournaments'][0]['name'],'Neon Cup')
        self.assertNotIn(USER_A,json.dumps(data))

    def test_competitive_live_only_excludes_private_challenges_and_secrets(self):
        rows=web_club.live_competitive_matches()
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['frame'],6)
        self.assertEqual(rows[0]['bowlers'],['Saint'])
        self.assertNotIn('NEVER_REVEAL',json.dumps(rows))
        self.assertNotIn('owner_id',json.dumps(rows))

    def test_recent_results_only_published_complete_fixtures(self):
        with sqlite3.connect(self.path) as db:
            db.executescript("""
                CREATE TABLE fixtures(id INTEGER PRIMARY KEY, competition_id INTEGER,
                   home_id INTEGER, away_id INTEGER, home_score INTEGER, away_score INTEGER,
                   status TEXT, played_at TEXT);
                INSERT INTO competitions VALUES (3,'Singles Cup','cup','active','individual',1);
                INSERT INTO competitions VALUES (4,'Private Draft','cup','draft','individual',1);
                INSERT INTO competition_standings VALUES (3,1,1,1,0,0,3,180,100);
                INSERT INTO fixtures VALUES (1,3,1,2,180,100,'complete',datetime('now'));
                INSERT INTO fixtures VALUES (2,3,1,2,190,100,'scheduled',datetime('now'));
                INSERT INTO fixtures VALUES (3,4,1,2,200,100,'complete',datetime('now'));
            """)
        results = web_club.recent_competitive_results()
        self.assertEqual(len(results),1)
        self.assertEqual(results[0]['home'],'Saint <script>')
        self.assertEqual(results[0]['away'],'Other Bowler')
        self.assertEqual(results[0]['home_score'],180)
        singles = next(c for c in web_club.competition_dashboard()['competitions']
                       if c['name']=='Singles Cup')
        self.assertEqual(singles['standings'][0]['name'],'Saint <script>')

    def test_stale_match_snapshot_is_not_presented_as_live(self):
        with sqlite3.connect(self.path) as db:
            db.execute("UPDATE active_sessions SET updated_at=datetime('now','-3 hours') "
                       "WHERE channel_id=12")
        self.assertEqual(web_club.live_competitive_matches(), [])

    def test_all_club_data_functions_fail_closed_before_import(self):
        with patch.dict(os.environ,{'BOWLING_DATA_READY':'0'}):
            self.assertIsNone(web_club.personal_dashboard(USER_A))
            self.assertIsNone(web_club.competition_dashboard())
            self.assertIsNone(web_club.live_competitive_matches())


class ClubRoutes(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.client = TestClient(TestServer(public_site.create_public_app(None)))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()

    async def test_preview_pages_are_readable_without_database(self):
        with patch('services.public_site.migration_ready',return_value=False):
            # Original closure already bound; readiness in this test is false by default.
            pass
        for path in ('/club','/club/me','/club/competitions','/club/live'):
            response=await self.client.get(path)
            self.assertEqual(response.status,200,path)
            body=await response.text()
            self.assertIn('GUTTER SAINTS',body)
            self.assertNotIn('DISCORD_OAUTH_CLIENT_SECRET',body)
        me=await self.client.get('/api/v1/me')
        self.assertEqual(me.status,401)
        start=await self.client.get('/auth/discord/start')
        self.assertEqual(start.status,503)

    async def test_no_public_bowling_actions(self):
        for path in ('/api/v1/roll','/api/v1/admin/upload','/api/v1/member/'+USER_A):
            response=await self.client.post(path,json={'owner_id':USER_A,'pins':10})
            self.assertIn(response.status,(404,405),path)

    async def test_oauth_flow_uses_http_only_cookie_and_discord_verified_id(self):
        # Recreate app with a ready_fn that returns true and injectable Discord API.
        from services.web_club_ui import register_club_routes
        app=public_site.create_public_app(None)
        # The closure bound to public_site.migration_ready; in these tests patch
        # the OAuth manager's config and the data readiness function externally.
        original=public_site.migration_ready
        public_site.migration_ready=lambda:True
        self.addCleanup(lambda:setattr(public_site,'migration_ready',original))
        second=TestClient(TestServer(public_site.create_public_app(None)))
        await second.start_server()
        try:
            with patch.object(web_oauth,'settings',return_value=AUTH), \
                 patch.object(web_oauth,'exchange_and_identify',
                              new=AsyncMock(return_value={'id':USER_A,'username':'Member'})), \
                 patch.object(web_club,'personal_dashboard',return_value={'bowler':None,
                     'statistics':None,'progress':None,'recent':[],'honours':[],
                     'achievements':[],'teams':[]}):
                start=await second.get('/auth/discord/start',allow_redirects=False)
                self.assertEqual(start.status,302)
                self.assertIn('secure',start.headers['Set-Cookie'].lower())
                self.assertIn('httponly',start.headers['Set-Cookie'].lower())
                url=start.headers['Location']
                state=parse_qs(urlsplit(url).query)['state'][0]
                verifier=start.cookies[web_oauth.OAUTH_COOKIE].value
                callback=await second.get('/auth/discord/callback?state='+state+'&code=abc',
                    headers={'Cookie':web_oauth.OAUTH_COOKIE+'='+verifier},
                    allow_redirects=False)
                self.assertEqual(callback.status,302)
                cookie=callback.cookies[web_oauth.COOKIE_NAME].value
                me=await second.get('/api/v1/me?owner_id='+USER_B,
                    headers={'Cookie':web_oauth.COOKIE_NAME+'='+cookie})
                self.assertEqual(me.status,200)
                self.assertEqual((await me.json())['display_name'],'Member')
                bad=await second.get('/auth/discord/callback?state='+state+'&code=abc',
                    headers={'Cookie':web_oauth.OAUTH_COOKIE+'='+verifier},
                    allow_redirects=False)
                self.assertEqual(bad.status,403)
        finally:
            await second.close()

    async def test_html_escaping_and_api_no_cache(self):
        from services.web_club_ui import _personal_page
        s=web_oauth.UserSession(USER_A,'Name', 'csrf',100)
        profile={'bowler':{'name':'<script>alert(1)</script>','rank':1,'handedness':'R',
                   'accuracy':1,'style':1,'flair':1,'consistency':1,'spin':1,'nerves':1,
                   'sprite_key':'01_cardigan_classic'},
                 'statistics':{},'progress':{},'recent':[],'honours':[],'achievements':[],'teams':[]}
        rendered=_personal_page(profile,s)
        self.assertNotIn('<script>',rendered)
        self.assertIn('&lt;script&gt;',rendered)
        r=await self.client.get('/api/v1/public/live')
        self.assertEqual(r.headers['Cache-Control'],'no-store')


if __name__=='__main__':
    unittest.main()
