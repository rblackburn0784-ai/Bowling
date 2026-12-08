"""v2.9.8a — Connected Club acceptance and presentation regression checks."""
import os
import re
import unittest
from unittest.mock import patch

from aiohttp.test_utils import TestClient, TestServer

from services.public_site import create_public_app
from services import web_club_ui
from services.web_oauth import UserSession


class ClubPreviewAcceptance(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.env=patch.dict(os.environ,{
            'BOWLING_DATA_READY':'0',
            'DISCORD_OAUTH_CLIENT_ID':'',
            'DISCORD_OAUTH_CLIENT_SECRET':'',
            'DISCORD_OAUTH_REDIRECT_URI':'',
        })
        self.env.start()
        self.app=create_public_app(None)
        self.client=TestClient(TestServer(self.app))
        await self.client.start_server()

    async def asyncTearDown(self):
        await self.client.close()
        self.env.stop()

    async def test_all_club_pages_prevent_shared_cookie_caching(self):
        for uri in ('/club','/club/me','/club/competitions','/club/live',
                    '/api/v1/public/live','/api/v1/public/competitions'):
            with self.subTest(uri=uri):
                response=await self.client.get(uri)
                self.assertIn(response.status,(200,401))
                self.assertEqual(response.headers.get('Cache-Control'),'no-store')
                self.assertEqual(response.headers.get('Vary'),'Cookie')

    async def test_homepage_remains_public_cacheable(self):
        response=await self.client.get('/')
        self.assertEqual(response.status,200)
        self.assertIn('public',response.headers.get('Cache-Control',''))

    async def test_preview_has_explicit_status_and_no_broken_login_link(self):
        response=await self.client.get('/club')
        text=await response.text()
        self.assertIn('Preview mode — player data protected',text)
        self.assertIn('Discord connection pending',text)
        self.assertIn('aria-disabled="true"',text)
        self.assertNotIn('href="/auth/discord/start"',text)
        self.assertIn('No careers or scores are being reset',text)
        self.assertNotIn('Sign in with Discord</a>',text)

    async def test_keyboard_nav_and_mobile_accessibility(self):
        for uri,active in (('/club','/club'),('/club/competitions','/club/competitions'),
                           ('/club/live','/club/live'),('/club/me','/club/me')):
            with self.subTest(uri=uri):
                response=await self.client.get(uri)
                text=await response.text()
                self.assertIn('href="#main-content">Skip to content',text)
                self.assertIn('aria-label="Club navigation"',text)
                self.assertIn('id="main-content"',text)
                self.assertIn('prefers-reduced-motion',text)
                self.assertIn('@media(max-width:720px)',text)
                if uri!='/club/me':
                    self.assertIn('href="'+active+'" aria-current="page"',text)

    async def test_private_profile_api_not_open_to_visitor_or_owner_id_spoof(self):
        response=await self.client.get('/api/v1/me?owner_id=987654321012345678')
        self.assertEqual(response.status,401)
        self.assertEqual(response.headers.get('Cache-Control'),'no-store')

    async def test_sign_out_requires_actual_session_and_csrf(self):
        response=await self.client.post('/auth/logout',data={'csrf':'forged'},
                                        allow_redirects=False)
        self.assertEqual(response.status,403)
        self.assertEqual(response.headers.get('Cache-Control'),'no-store')

    async def test_live_alley_empty_state_does_not_claim_live_play(self):
        response=await self.client.get('/club/live')
        text=await response.text()
        self.assertIn('Player records not connected yet',text)
        self.assertNotIn('http-equiv="refresh"',text)


class ClubHtmlAcceptance(unittest.TestCase):
    def test_mobile_standings_headers_accessible_and_only_numbers_aligned(self):
        result=web_club_ui._table(('Team','Played','Status'),
                                  [('Saints',3,'active'),('Visitors',0,'complete')])
        self.assertIn('scope="col"',result)
        self.assertEqual(result.count('class="num"'),2)
        self.assertIn('>active</td>',result)
        self.assertIn('>complete</td>',result)

    def test_unsafe_player_names_are_escaped_in_shell(self):
        session=UserSession('123456789012345678','<script>bad</script>','csrf',99999999)
        result=web_club_ui._shell('My Bowler','hello',session=session)
        self.assertNotIn('<script>bad</script>',result)
        self.assertIn('&lt;script&gt;bad&lt;/script&gt;',result)
        self.assertNotIn('href="/auth/discord/start"',result)

    def test_header_signin_only_enabled_when_real_login_is_available(self):
        disabled=web_club_ui._shell('Connected Club','Content')
        enabled=web_club_ui._shell('Connected Club','Content',login_available=True)
        self.assertNotIn('href="/auth/discord/start"',disabled)
        self.assertIn('href="/auth/discord/start"',enabled)

    def test_saved_match_card_explains_snapshot_not_live_video(self):
        html=web_club_ui._live_page([{'bowlers':['A','B'],'frame':4,
                                      'lane':'sport','updated_at':'2026-12-08 16:00:00'}])
        self.assertIn('Last saved:',html)
        self.assertIn('Games may be paused',html)
        self.assertIn('Frame 4',html)
        self.assertNotIn('rng_state',html)
        self.assertNotIn('owner_id',html)

if __name__ == '__main__':
    unittest.main()
